#!/usr/bin/env bash
# Build an H4 firmware tree and report its flash footprint.
# Usage: buildtest.sh <tree> <label>
set -euo pipefail
TREE="$1"; LABEL="$2"
cd "$TREE"
make TARGET=F303 clean >/dev/null 2>&1 || true
if ! make TARGET=F303 -j4 > "/tmp/build-$LABEL.log" 2>&1; then
  echo "BUILD FAILED ($LABEL) - tail of log:"; tail -25 "/tmp/build-$LABEL.log"; exit 1
fi
BIN=$(ls build/*.bin 2>/dev/null | head -1)
ELF=$(ls build/*.elf 2>/dev/null | head -1)
echo "### $LABEL"
echo "bin: $BIN  $(stat -c%s "$BIN") bytes"
arm-none-eabi-size "$ELF"
echo "first 2 vectors (initial SP, reset handler):"
python - "$BIN" <<'PY'
import sys,struct
d=open(sys.argv[1],'rb').read(8)
sp,rst=struct.unpack('<II',d)
print("  MSP   = 0x%08X" % sp)
print("  Reset = 0x%08X" % rst)
PY
arm-none-eabi-objdump -h "$ELF" | awk '/vectors|\.text|\.rodata|\.data|\.bss/ {print "  "$2" size=0x"$3" vma=0x"$4}'
