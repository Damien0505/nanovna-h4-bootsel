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
"""Boot the loader against a card built by tools/add-firmware.sh, using the
real relinked firmware images rather than small stand-ins."""
import sys, os, struct, glob
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fat16 import Fat16
from boot import Run, jog_script, crc32, parse_state

CARD = sys.argv[1] if len(sys.argv) > 1 else None
assert CARD and os.path.isdir(os.path.join(CARD, "FIRMWARE")), "pass the card dir"

src = os.path.join(CARD, "FIRMWARE")
index = open(os.path.join(src, "INDEX.TXT"), "rb").read()
bins = sorted(glob.glob(os.path.join(src, "*.BIN")))

f = Fat16(size_mb=32)
d = f.mkdir("FIRMWARE")
f.add_file(d, "INDEX.TXT", index)
for b in bins:
    f.add_file(d, os.path.basename(b), open(b, "rb").read())
card = f.finish()
print("card: %s" % ", ".join(os.path.basename(b) + " (%d B)" % os.path.getsize(b)
                             for b in bins))

# hold at power-on, release, then pick entry 2 (DipStick, the 144 KB one)
jog = jog_script((0, 4, {"push"}), (40, 48, {"down"}), (90, 130, {"push"}))
r = Run(card, jog, label="real images, pick DipStick").go(budget=4_000_000_000).report()
h = r.h
st = parse_state(h.flash)
want = open(os.path.join(src, "DIPSTICK.BIN"), "rb").read()
got = bytes(h.flash[0x4000:0x4000 + len(want)])
print("    chose            : %s" % st["name"])
print("    image len        : %d (file %d)" % (st["image_len"], len(want)))
print("    slot == file     : %s" % (got == want))
print("    crc matches file : %s" % (st["image_crc"] == crc32(want)))
print("    settings range   : 0x%08X +0x%X" % (st["set_start"], st["set_len"]))
ok = (r.died is None and h.app_entered and got == want
      and st["image_crc"] == crc32(want) and st["set_start"] == 0x0802D800)
print("\n%s" % ("PASS" if ok else "FAIL"))
sys.exit(0 if ok else 1)
