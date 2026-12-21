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
#     --keep         keep the build tree
#
# There is no way to do this to a prebuilt .bin: a firmware's absolute
# addresses are fixed at link time, so it has to be rebuilt from source.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_BASE=0x08004000
OUT="$PWD/firmware-out"
NAME=""; FILE=""; VERSION=""; BRANCH=""; CARD=""; KEEP=0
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
for f in hardware.h NANOVNA_STM32_F303/STM32F303xC.ld NANOVNA_STM32_F303/board.c Makefile; do
  [ -f "$TREE/$f" ] || {
    echo "This does not look like a NanoVNA-D-derived H4 tree: $f is missing." >&2
    echo "Only F303 forks of NanoVNA-D can be relinked by this script." >&2
    exit 1; }
done

NAME="${NAME:-$DEFAULT_NAME}"
[ ${#NAME} -le 19 ] || { echo "--name must be 19 characters or fewer" >&2; exit 1; }

# ------------------------------------------------------------------ relink
say "relinking to $APP_BASE"
bash "$HERE/relink.sh" "$TREE" "$APP_BASE"

# ------------------------------------------------------------------- build
say "building"
BUILD_LOG="$WORK/build.log"
if ! ( cd "$TREE" && make TARGET=F303 -j4 ) >"$BUILD_LOG" 2>&1; then
  if grep -q "incompatible-pointer-types" "$BUILD_LOG"; then
    # tinyPFA's DMTD branch needs this on GCC 14; upstream pins GCC 11.
    echo "   retrying with -Wno-incompatible-pointer-types (GCC 14 strictness)"
    OPT="$(sed -n 's/^USE_OPT = //p' "$TREE/Makefile" | head -1)"
    OPT="${OPT:--Os -std=c11 --specs=nano.specs}"
    ( cd "$TREE" && make TARGET=F303 clean >/dev/null 2>&1 || true
      make TARGET=F303 -j4 \
        USE_OPT="$OPT -ffast-math -fsingle-precision-constant -Wno-incompatible-pointer-types" \
      ) >"$BUILD_LOG" 2>&1 || { tail -25 "$BUILD_LOG"; exit 1; }
  else
    tail -25 "$BUILD_LOG"; exit 1
  fi
fi

BIN="$(ls "$TREE"/build/*.bin 2>/dev/null | head -1)"
[ -n "$BIN" ] || { echo "the build produced no .bin" >&2; tail -20 "$BUILD_LOG"; exit 1; }

# ------------------------------------------------------- layout and checks
SET_START="$(python "$HERE/fwinfo.py" "$TREE" settings_start)"
SET_LEN="$(python "$HERE/fwinfo.py" "$TREE" settings_len)"
[ -n "$VERSION" ] || VERSION="$(python "$HERE/fwinfo.py" "$TREE" version)"
SIZE="$(stat -c%s "$BIN")"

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
