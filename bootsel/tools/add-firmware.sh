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
# Turn a NanoVNA-D-derived firmware source tree into a card-ready image.
#
#   add-firmware.sh <git-url|path> [options]
#
#     --branch B     branch to clone (git URLs only)
#     --name N       menu name, up to 19 chars   (default: repo/dir name)
#     --file F       8.3 file name on the card   (default: from --name)
#     --version V    version column              (default: detected)
#     --out DIR      where to put the .BIN       (default: ./firmware-out)
#     --card PATH    also copy to PATH/FIRMWARE/ and update its INDEX.TXT
#     --base ADDR    app base                    (default: 0x08004000)
#     --make V=X     pass a make variable through, repeatable.  Needed for
#                    forks with hardware variants: NanoVNA-X builds for the
#                    ZeeTK mixer with --make RF_PROFILE=ZK, and without it
#                    silently produces the STANDARD image instead.
#     --keep         keep the build tree
#
# There is no way to do this to a prebuilt .bin: a firmware's absolute
# addresses are fixed at link time, so it has to be rebuilt from source.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_BASE=0x08004000
OUT="$PWD/firmware-out"
NAME=""; FILE=""; VERSION=""; BRANCH=""; CARD=""; KEEP=0
MAKE_VARS=()
SRC="${1:-}"; shift || true

[ -n "$SRC" ] || { sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'; exit 1; }

while [ $# -gt 0 ]; do
  case "$1" in
    --branch)  BRANCH="$2"; shift 2 ;;
    --name)    NAME="$2";   shift 2 ;;
    --file)    FILE="$2";   shift 2 ;;
    --version) VERSION="$2";shift 2 ;;
    --out)     OUT="$2";    shift 2 ;;
    --card)    CARD="$2";   shift 2 ;;
    --base)    APP_BASE="$2"; shift 2 ;;
    --make)    MAKE_VARS+=("$2"); shift 2 ;;
    --keep)    KEEP=1;      shift ;;
    *) echo "unknown option: $1" >&2; exit 1 ;;
  esac
done

command -v arm-none-eabi-gcc >/dev/null || {
  echo "arm-none-eabi-gcc is not on PATH." >&2
  echo "  export PATH=\"<repo>/toolchain/bin:\$PATH\"" >&2; exit 1; }

say() { printf '\n== %s\n' "$*"; }

# ---------------------------------------------------------------- get a tree
WORK="$(mktemp -d)"
cleanup() { [ "$KEEP" = 1 ] || rm -rf "$WORK"; }
trap cleanup EXIT

case "$SRC" in
  *://*|git@*)
    say "cloning $SRC${BRANCH:+ ($BRANCH)}"
    git clone --depth 1 -q ${BRANCH:+-b "$BRANCH"} "$SRC" "$WORK/src"
    DEFAULT_NAME="$(basename "${SRC%.git}")"
    ;;
  *)
    [ -d "$SRC" ] || { echo "no such directory: $SRC" >&2; exit 1; }
    say "copying $SRC"
    cp -r "$SRC" "$WORK/src"
    rm -rf "$WORK/src/build"      # stale objects would silently pass as a build
    DEFAULT_NAME="$(basename "$(cd "$SRC" && pwd)")"
    ;;
esac
TREE="$WORK/src"

# ------------------------------------------------------------------- sanity
# Two tree layouts are in the wild: NanoVNA-D's flat one, with hardware.h and
# NANOVNA_STM32_F303/ at the root, and NanoVNA-X's src//include//boards/ one.
# Test for the things both must have rather than for either one's paths.
[ -f "$TREE/Makefile" ] || {
  echo "This does not look like a firmware tree: no Makefile." >&2; exit 1; }

BOARD_LD=""
while IFS= read -r cand; do
  [ -f "$(dirname "$cand")/board.c" ] || continue
  BOARD_LD="$cand"; break
done <<EOF
$(find "$TREE" -name STM32F303xC.ld -not -path '*/ChibiOS/*' \
       -not -path '*/third_party/*' -not -path '*/build/*' 2>/dev/null | sort)
EOF
[ -n "$BOARD_LD" ] || {
  echo "No STM32F303xC.ld with a board.c beside it: this is not an F303 tree." >&2
  echo "Only F303 forks of NanoVNA-D can be relinked by this script." >&2
  exit 1; }

grep -q "TARGET" "$TREE/Makefile" || {
  echo "The Makefile has no TARGET switch; cannot select the F303 build." >&2
  exit 1; }

python "$HERE/fwinfo.py" "$TREE" >/dev/null || {
  echo "Could not read the flash layout from this tree -- see above." >&2
  exit 1; }

NAME="${NAME:-$DEFAULT_NAME}"
[ ${#NAME} -le 19 ] || { echo "--name must be 19 characters or fewer" >&2; exit 1; }

# ------------------------------------------------------------------ relink
say "relinking to $APP_BASE"
[ ${#MAKE_VARS[@]} -eq 0 ] || printf '   make vars: %s\n' "${MAKE_VARS[*]}"
bash "$HERE/relink.sh" "$TREE" "$APP_BASE"

# ------------------------------------------------------------------- build
say "building"
BUILD_LOG="$WORK/build.log"

# The tree's own USE_OPT for F303, so a retry that has to set USE_OPT on the
# command line does not quietly drop the flags the firmware expects.  Taking
# the first "USE_OPT = ..." misses forks that pick per-target flags, so prefer
# the one inside an F303 branch when there is one.
tree_opt() {
  awk '/ifeq \(\$\(TARGET\),F303\)/ {inblk=1}
       inblk && /^[[:space:]]*USE_OPT[[:space:]]*=/ {sub(/^[^=]*=[[:space:]]*/, ""); print; exit}
       /^[[:space:]]*endif/ && inblk {inblk=0}' "$TREE/Makefile" | head -1
}

build_with() {        # build_with <label> [extra make args...]
  local label="$1"; shift
  [ -n "$label" ] && echo "   $label"
  ( cd "$TREE" && make TARGET=F303 ${MAKE_VARS+"${MAKE_VARS[@]}"} clean >/dev/null 2>&1 || true
    cd "$TREE" && make TARGET=F303 -j4 ${MAKE_VARS+"${MAKE_VARS[@]}"} "$@" ) \
      >"$BUILD_LOG" 2>&1
}

OPT="$(tree_opt)"
[ -n "$OPT" ] || OPT="$(sed -n 's/^USE_OPT = //p' "$TREE/Makefile" | head -1)"
OPT="${OPT:--Os -std=c11 --specs=nano.specs}"
OPT_EXTRA="-ffast-math -fsingle-precision-constant"

# Build, and on a failure we recognise, add one fix and build again.  A loop
# rather than a single retry because the fixes compose: NanoVNA-X needs the
# USE_LDOPT fix to get as far as linking, and only then shows the overflow
# that calls for -Os.  Each fix is applied at most once, so this terminates.
MAKE_ARGS=()
USE_OPT_SET=0; LDOPT_FIXED=0; PTR_FIXED=0

set_opt() {           # replace or add USE_OPT in MAKE_ARGS
  local newopt="$1" out=() a
  for a in ${MAKE_ARGS+"${MAKE_ARGS[@]}"}; do
    case "$a" in USE_OPT=*) ;; *) out+=("$a") ;; esac
  done
  MAKE_ARGS=(${out+"${out[@]}"} USE_OPT="$newopt")
  USE_OPT_SET=1
}

CUR_OPT="$OPT"
for attempt in 1 2 3 4; do
  if build_with "" ${MAKE_ARGS+"${MAKE_ARGS[@]}"}; then
    break
  fi

  if [ "$PTR_FIXED" = 0 ] && grep -q "incompatible-pointer-types" "$BUILD_LOG"; then
    # tinyPFA's DMTD branch needs this on GCC 14; upstream pins GCC 11.
    echo "   -Wno-incompatible-pointer-types (GCC 14 is stricter than upstream's GCC 11)"
    CUR_OPT="$CUR_OPT -Wno-incompatible-pointer-types"
    set_opt "$CUR_OPT $OPT_EXTRA"; PTR_FIXED=1; continue
  fi

  if [ "$LDOPT_FIXED" = 0 ] \
     && grep -qE "unrecognized command-line option '--" "$BUILD_LOG"; then
    # NanoVNA-X does "USE_LDOPT += --print-memory-usage" on an empty variable,
    # so USE_LDOPT keeps a leading space, and ChibiOS rules.mk splices it into
    # a comma-joined -Wl, list -- which the space then splits in two.  Setting
    # it on the command line drops the space (make ignores the += as well).
    LDO="$(sed -n 's/^USE_LDOPT[[:space:]]*+\?=[[:space:]]*//p' "$TREE/Makefile" \
           | tr '\n' ' ' | sed 's/[[:space:]][[:space:]]*/ /g; s/^ //; s/ $//')"
    if [ -n "$LDO" ]; then
      echo "   USE_LDOPT=\"$LDO\" (a leading space was splitting the -Wl, list)"
      MAKE_ARGS+=(USE_LDOPT="$LDO"); LDOPT_FIXED=1; continue
    fi
  fi

  if ! printf '%s' "$CUR_OPT" | grep -q -- '-Os' \
     && grep -qE "region \`?flash0'? overflowed|will not fit in region" "$BUILD_LOG"; then
    # A fork tuned to fill flash at 0x08000000 can miss by less than the
    # loader's 16 KB.  NanoVNA-X builds at -O2 and leaves 10.8 KB spare, so it
    # overruns by 5.6 KB; at -Os it fits.  Say so rather than leave the user
    # to work it out from a byte count.
    OVER="$(grep -oE "overflowed by [0-9]+ bytes" "$BUILD_LOG" | head -1)"
    echo "   does not fit at upstream's optimisation level (${OVER:-overflow}); trying -Os"
    CUR_OPT="$(printf '%s' "$CUR_OPT" | sed 's/-O[0123gz]/-Os/g')"
    printf '%s' "$CUR_OPT" | grep -q -- '-Os' || CUR_OPT="-Os $CUR_OPT"
    set_opt "$CUR_OPT $OPT_EXTRA"; continue
  fi

  tail -25 "$BUILD_LOG"
  echo "" >&2
  echo "Build failed and the error is not one this script knows how to fix." >&2
  echo "Full log: $BUILD_LOG (re-run with --keep to retain it)" >&2
  exit 1
done

if [ "$USE_OPT_SET" = 1 ]; then
  echo "   built with USE_OPT=\"$CUR_OPT $OPT_EXTRA\""
fi

BIN="$(ls "$TREE"/build/*.bin 2>/dev/null | head -1)"
[ -n "$BIN" ] || { echo "the build produced no .bin" >&2; tail -20 "$BUILD_LOG"; exit 1; }

# ------------------------------------------------------- layout and checks
SET_START="$(python "$HERE/fwinfo.py" "$TREE" settings_start)"
SET_LEN="$(python "$HERE/fwinfo.py" "$TREE" settings_len)"
[ -n "$VERSION" ] || VERSION="$(python "$HERE/fwinfo.py" "$TREE" version)"
SIZE="$(stat -c%s "$BIN")"

# A fork tuned to fill flash at 0x08000000 can miss by less than the loader.
# NanoVNA-X builds at -O2 and leaves 10.8 KB spare, so it overruns a 16 KB
# loader by 5.6 KB; at -Os it is 98,440 B and fits.  Retry once at -Os rather
# than make the user work that out from a byte count.
ROOM=$(( $(printf '%d' "$SET_START") - $(printf '%d' "$APP_BASE") ))
if [ "$SIZE" -gt "$ROOM" ] && ! printf '%s\n' "${MAKE_ARGS[@]:-}" | grep -q '\-Os'; then
  echo "   $SIZE B overruns the $ROOM B slot by $(( SIZE - ROOM )) B; retrying at -Os"
  OS_OPT="$(printf '%s' "$OPT" | sed 's/-O[0123sgz]\b/-Os/g')"
  case "$OS_OPT" in *-Os*) ;; *) OS_OPT="-Os $OS_OPT" ;; esac
  MAKE_ARGS+=(USE_OPT="$OS_OPT $OPT_EXTRA")
  build_with "building at -Os" "${MAKE_ARGS[@]}" || { tail -25 "$BUILD_LOG"; exit 1; }
  BIN="$(ls "$TREE"/build/*.bin 2>/dev/null | head -1)"
  [ -n "$BIN" ] || { echo "the -Os build produced no .bin" >&2; exit 1; }
  SIZE="$(stat -c%s "$BIN")"
  echo "   -Os image is $SIZE B"
fi

python - "$BIN" "$APP_BASE" "$SET_START" <<'PY' || exit 1
import struct, sys
binf, base, sstart = sys.argv[1], int(sys.argv[2], 16), int(sys.argv[3], 16)
d = open(binf, 'rb').read()
sp, reset = struct.unpack('<II', d[:8])
ok = True
if not (0x20000000 <= sp <= 0x2000A000):
    print("   !! initial stack pointer 0x%08X is not in RAM" % sp); ok = False
if not (base <= (reset & ~1) < sstart):
    print("   !! reset vector 0x%08X is not inside the app slot -- the relink "
          "did not take" % reset); ok = False
if base + len(d) > sstart:
    print("   !! image overruns its own settings region by %d bytes"
          % (base + len(d) - sstart)); ok = False
print("   reset vector 0x%08X, stack 0x%08X -- relink verified" % (reset, sp))
sys.exit(0 if ok else 1)
PY

# ------------------------------------------------------------------ output
if [ -z "$FILE" ]; then
  STEM="$(echo "$NAME" | tr -cd 'A-Za-z0-9' | tr '[:lower:]' '[:upper:]' | cut -c1-8)"
  FILE="${STEM}.BIN"
fi
mkdir -p "$OUT"
cp "$BIN" "$OUT/$FILE"
LINE="$(printf '%-11s | %-12s | %s | %-7s | %s' \
        "$NAME" "$FILE" "$SET_START" "$SET_LEN" "$VERSION")"

say "done"
printf '   image     %s  (%s bytes)\n' "$OUT/$FILE" "$SIZE"
printf '   headroom  %s bytes before its settings region\n' \
       "$(( $(printf '%d' "$SET_START") - $(printf '%d' "$APP_BASE") - SIZE ))"
printf '\n   INDEX.TXT line:\n   %s\n\n' "$LINE"

# ------------------------------------------------------------------- card
if [ -n "$CARD" ]; then
  [ -d "$CARD" ] || { echo "no such card path: $CARD" >&2; exit 1; }
  mkdir -p "$CARD/FIRMWARE"
  cp "$OUT/$FILE" "$CARD/FIRMWARE/$FILE"
  IDX="$CARD/FIRMWARE/INDEX.TXT"
  [ -f "$IDX" ] || printf '# name | file | settings start | length | version\n' > "$IDX"
  # replace any existing line for this name, else append
  python - "$IDX" "$NAME" "$LINE" <<'PY'
import io, sys
idx, name, line = sys.argv[1], sys.argv[2], sys.argv[3]
out, done = [], False
for raw in io.open(idx, encoding='utf-8', errors='replace').read().splitlines():
    first = raw.split('|')[0].strip()
    if first == name and not raw.lstrip().startswith('#'):
        out.append(line); done = True
    else:
        out.append(raw)
if not done:
    out.append(line)
io.open(idx, 'w', encoding='ascii', newline='\r\n').write('\n'.join(out) + '\n')
print("   card updated: %s" % idx)
PY
fi
