#!/usr/bin/env python3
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
"""Verify relinked H4 images: footprint, settings region, overlap, vectors."""
import os, re, struct, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fwinfo import layout

ROOT = r'F:/Github/NanoVNA-H4'
LOADER_END = 0x08004000
FLASH_END  = 0x08040000
TREES = [('NanoVNA-D','work-nanovna-d','H4'),
         ('DipStick', 'work-dipstick','H4'),
         ('tinyPFA',  'work-tinypfa','ch'),
         ('NanoVNA-X','work-nanovna-x','H4-ZK')]


rows, problems = [], []
for name, tree, proj in TREES:
    d    = os.path.join(ROOT, tree)
    binf = os.path.join(d, 'build', proj + '.bin')
    size = os.path.getsize(binf)
    sp, reset = struct.unpack('<II', open(binf,'rb').read(8))
    lay = layout(d)
    full = lay['settings_len']
    set_start = lay['settings_start']
    img_end   = LOADER_END + size
    gap       = set_start - img_end
    rows.append((name, size, img_end, set_start, gap, sp, reset,
                 lay['savearea_max'], full))
    if reset >> 12 != LOADER_END >> 12 and not (LOADER_END <= reset < set_start):
        problems.append('%s: reset vector 0x%08X outside app slot' % (name, reset))
    if gap < 0:
        problems.append('%s: image OVERLAPS its settings region by %d bytes' % (name, -gap))
    if sp < 0x20000000 or sp > 0x2000A000:
        problems.append('%s: suspicious initial MSP 0x%08X' % (name, sp))

print('Loader region : 0x08000000 .. 0x%08X  (%d KB)'
      % (LOADER_END, (LOADER_END-0x08000000)//1024))
print()
hdr = ('firmware','image B','img end','settings@','gap B','cal slots','settings B')
print('%-11s %9s %-11s %-11s %9s %10s %11s' % hdr)
print('-'*78)
for n,s,ie,ss,g,sp,rst,slots,full in rows:
    print('%-11s %9d 0x%08X  0x%08X  %9d %10d %11d' % (n,s,ie,ss,g,slots,full))
print()
for n,s,ie,ss,g,sp,rst,slots,full in rows:
    print('%-11s MSP=0x%08X  Reset=0x%08X  (slot base 0x%08X)' % (n,sp,rst,LOADER_END))
print()
print('total flash used (image + settings), of 262144:')
for n,s,ie,ss,g,sp,rst,slots,full in rows:
    tot = (LOADER_END-0x08000000) + s + full
    print('  %-11s %7d B  (%.1f%%)   headroom before settings: %d B'
          % (n, tot, 100.0*tot/262144, g))
print()
print('PROBLEMS: ' + ('none' if not problems else ''))
for p in problems: print('  !! ' + p)
sys.exit(1 if problems else 0)
