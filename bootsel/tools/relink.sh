#!/usr/bin/env bash
# Relink a NanoVNA-D-derived H4 firmware to run from an offset in flash,
# so a boot selector can live in the first sectors.
#
# Usage: relink.sh <source-tree> [app_base_hex] [app_len_k]
#   defaults: 0x08004000 (16 KB loader), 126k app region
#
# Changes made:
#   1. NANOVNA_STM32_F303/STM32F303xC.ld : flash0 org/len
#   2. NANOVNA_STM32_F303/board.c        : set SCB->VTOR in __early_init()
set -euo pipefail

TREE="${1:?source tree required}"
BASE="${2:-0x08004000}"
# Loader size in KB = BASE - 0x08000000. The app region length is the tree's
# own original flash0 length minus that, so each firmware keeps its native
# settings-region start address (which does not move when code is relocated).
LOADER_K=$(( ( $(printf '%d' "$BASE") - 134217728 ) / 1024 ))

LD="$TREE/NANOVNA_STM32_F303/STM32F303xC.ld"
BC="$TREE/NANOVNA_STM32_F303/board.c"
[ -f "$LD" ] || { echo "no $LD"; exit 1; }
[ -f "$BC" ] || { echo "no $BC"; exit 1; }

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
