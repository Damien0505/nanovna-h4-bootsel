#!/usr/bin/env python3
"""Verify relinked H4 images: footprint, settings region, overlap, vectors."""
import os, re, struct, sys

ROOT = r'F:/Github/NanoVNA-H4'
LOADER_END = 0x08004000
FLASH_END  = 0x08040000
TREES = [('NanoVNA-D','work-nanovna-d','H4'),
         ('DipStick', 'work-dipstick','H4'),
         ('tinyPFA',  'work-tinypfa','ch')]

def defs(path):
    """Pull the F303 branch of the layout #defines out of hardware.h."""
    txt = open(path, encoding='utf-8', errors='replace').read()
    # the F303 block runs from NANOVNA_F303 to the #else
    m = re.search(r'defined\(NANOVNA_F303\)(.*?)#else', txt, re.S)
    blk = m.group(1) if m else txt
    out = {}
    for k in ('FLASH_TOTAL_SIZE','SAVEAREA_MAX','SAVE_CONFIG_SIZE',
              'SAVE_PROP_CONFIG_SIZE','DT_RESULTS_SIZE'):
        mm = re.search(r'#define\s+%s\s+(.+)' % k, blk)
        if not mm:
            mm = re.search(r'#define\s+%s\s+(.+)' % k, txt)
        if mm:
            v = mm.group(1).split('//')[0].split('/*')[0].strip()
            try:    out[k] = eval(v.replace('FLASH_PAGESIZE','0x800'))
            except Exception: out[k] = None
    return out

rows, problems = [], []
for name, tree, proj in TREES:
    d    = os.path.join(ROOT, tree)
    binf = os.path.join(d, 'build', proj + '.bin')
    size = os.path.getsize(binf)
    sp, reset = struct.unpack('<II', open(binf,'rb').read(8))
    h = defs(os.path.join(d, 'hardware.h'))
    full = h['SAVE_CONFIG_SIZE'] + (h.get('DT_RESULTS_SIZE') or 0) \
           + h['SAVEAREA_MAX'] * h['SAVE_PROP_CONFIG_SIZE']
    set_start = 0x08000000 + h['FLASH_TOTAL_SIZE'] - full
    img_end   = LOADER_END + size
    gap       = set_start - img_end
    rows.append((name, size, img_end, set_start, gap, sp, reset,
                 h['SAVEAREA_MAX'], full))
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
