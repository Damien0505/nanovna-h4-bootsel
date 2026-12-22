#!/usr/bin/env bash
# nanovna-h4-bootsel -- SD-card firmware selector for the NanoVNA-H4.
# Copyright (C) 2026 Damien (github.com/Damien0505)
#
# This program is free software: you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free Software
# Foundation, either version 3 of the License, or (at your option) any later
# version.
#
# This program is distributed in the hope that it will be useful, but WITHOUT
# ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE.  See the GNU General Public License for more
# details.  You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.
# Relink a NanoVNA-D-derived H4 firmware to run from an offset in flash,
# so a boot selector can live in the first sectors.
#
# Usage: relink.sh <source-tree> [app_base_hex] [app_len_k]
#   defaults: 0x08004000 (16 KB loader), 126k app region
#
# Changes made:
#   1. NANOVNA_STM32_F303/STM32F303xC.ld : flash0 org/len
#   2. NANOVNA_STM32_F303/board.c        : set SCB->VTOR in __early_init()
#   3. Makefile                          : -DCORTEX_VTOR_INIT=<base>
#
# Step 3 is the one that actually matters, and it is not optional.  ChibiOS's
# port_init(), called from chSysInit(), does
#     SCB->VTOR = CORTEX_VTOR_INIT;
# which defaults to 0x00000000.  That silently undoes step 2 (and anything the
# loader set before jumping).  At 0x08000000 it is harmless, because address 0
# aliases to main flash and the table is still correct; relocated, it points the
# table at the loader and the first interrupt vectors into whatever is there.
# Found on hardware: the board came up with its backlight on, nothing drawn and
# no USB, because chSysInit starts SysTick immediately after clearing VTOR.
set -euo pipefail

TREE="${1:?source tree required}"
BASE="${2:-0x08004000}"
# Loader size in KB = BASE - 0x08000000. The app region length is the tree's
# own original flash0 length minus that, so each firmware keeps its native
# settings-region start address (which does not move when code is relocated).
LOADER_K=$(( ( $(printf '%d' "$BASE") - 134217728 ) / 1024 ))

# Find the board's linker script and board.c.  NanoVNA-D keeps them in
# NANOVNA_STM32_F303/; NanoVNA-X restructured and keeps them in
# boards/STM32F303/.  Rather than keep a list of layouts, look for the
# STM32F303xC.ld that has a board.c beside it -- ChibiOS vendors its own copy
# of that linker script, but its ld/ directory holds nothing else, so the
# board.c test tells the board's script from the library's.
LD=""
while IFS= read -r cand; do
  [ -f "$(dirname "$cand")/board.c" ] || continue
  LD="$cand"; break
done <<EOF
$(find "$TREE" -name STM32F303xC.ld -not -path '*/ChibiOS/*' \
       -not -path '*/third_party/*' -not -path '*/build/*' 2>/dev/null | sort)
EOF

[ -n "$LD" ] || {
  echo "no STM32F303xC.ld with a board.c beside it under $TREE" >&2
  echo "Only F303 forks of NanoVNA-D can be relinked by this script." >&2
  exit 1; }
BC="$(dirname "$LD")/board.c"
echo "  board files: ${LD#$TREE/} , ${BC#$TREE/}"

# 1. linker script
if grep -q "org = $BASE" "$LD"; then
  echo "ld already relinked"
else
  ORIG_K=$(grep -oE '^\s*flash0\s*:\s*org = 0x08000000, len = [0-9]+k' "$LD" | grep -oE '[0-9]+k$' | tr -d k)
  [ -n "$ORIG_K" ] || { echo "could not read original flash0 length"; exit 1; }
  NEW_K=$(( ORIG_K - LOADER_K ))
  sed -i -E "s|^(\s*flash0\s*:\s*org = )0x08000000(, len = )[0-9]+k|\1$BASE\2${NEW_K}k|" "$LD"
  echo "  flash0: 0x08000000/${ORIG_K}k -> $BASE/${NEW_K}k (loader ${LOADER_K}k)"
  grep -nE '^\s*flash0' "$LD"
fi

# 2. VTOR relocation (raw write: no CMSIS include dependency)
if grep -q "E000ED08" "$BC"; then
  echo "board.c already patched"
else
  python - "$BC" "$BASE" <<'PY'
import sys, io, re
path, base = sys.argv[1], sys.argv[2]
src = io.open(path, encoding='utf-8', newline='').read()
m = re.search(r"void __early_init\(void\) \{(\r?\n)", src)
assert m, "__early_init not found"
nl = m.group(1)                      # preserve the file's line endings (CRLF here)
inject = m.group(0) + (
    "  /* Boot-selector support: vector table is not at 0x08000000. */" + nl +
    "  *((volatile uint32_t *)0xE000ED08U) = %sU;  /* SCB->VTOR */" % base + nl
)
src = src[:m.start()] + inject + src[m.end():]
io.open(path, 'w', encoding='utf-8', newline='').write(src)
print("patched VTOR ->", base)
PY
fi

# 3. CORTEX_VTOR_INIT -- see the header comment.  This is what keeps VTOR
#    pointing at the relocated table once the kernel starts.
MK="$TREE/Makefile"
[ -f "$MK" ] || { echo "no $MK"; exit 1; }
if grep -q "CORTEX_VTOR_INIT" "$MK"; then
  echo "Makefile already defines CORTEX_VTOR_INIT"
else
  python - "$MK" "$BASE" <<'PY'
import sys, io, re
path, base = sys.argv[1], sys.argv[2]
src = io.open(path, encoding='utf-8', newline='').read()
# Anchor on the tree's own last UDEFS line that is NOT inside a conditional.
#
# The depth test is the whole point.  NanoVNA-X's last UDEFS line is
#     ifeq ($(RF_PROFILE),ZK)
#     UDEFS += -D__ZEETK__
#     endif
# and appending after that would define CORTEX_VTOR_INIT only for ZK builds.
# A STANDARD build would then link with VTOR left at 0, which does not fail
# loudly: it comes up with the backlight on, nothing drawn and no USB.  That
# is a day of hardware bisection to find, so refuse to guess.
lines = src.splitlines(keepends=True)
depth, anchor, nl = 0, None, "\n"
for i, ln in enumerate(lines):
    s = ln.strip()
    if re.match(r"^(ifeq|ifneq|ifdef|ifndef)\b", s):
        depth += 1
    elif re.match(r"^endif\b", s):
        depth -= 1
    elif re.match(r"^UDEFS\s*\+?=", s) and depth == 0:
        anchor = i
        nl = "\r\n" if ln.endswith("\r\n") else "\n"
assert anchor is not None, (
    "no unconditional UDEFS line in %s -- refusing to append inside a "
    "conditional, where the define might not reach the build" % path)


class _M:                       # keep the rest of the code below unchanged
    def end(self):
        return sum(len(x) for x in lines[:anchor + 1])


m = _M()
# Comment on its own line: a trailing "# ..." on a make assignment keeps the
# spaces before it in the variable's value.
add = ("# ChibiOS port_init() zeroes SCB->VTOR unless this is set." + nl +
       "UDEFS+= -DCORTEX_VTOR_INIT=%sU" % base + nl)
src = src[:m.end()] + add + src[m.end():]
io.open(path, 'w', encoding='utf-8', newline='').write(src)
print("patched CORTEX_VTOR_INIT ->", base)
PY
fi
