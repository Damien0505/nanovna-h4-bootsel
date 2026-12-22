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
"""Render what the panel actually shows, straight out of the emulator.

Boots the real bootsel.bin against a four-firmware card and dumps the emulated
ST7796S framebuffer at the interesting moments.

The boot gesture here must be a LEVER, not the centre press.  Centre at
power-on is the loader's DFU escape hatch, taken in enter_rom_dfu_if_held()
before the clock or the panel is touched, so holding it renders a blank frame
every time.  This file held (0, 4, {"push"}) for a while after the gesture
changed and quietly produced six all-black PNGs; the committed images were
older ones from before the change, so nothing looked wrong.
"""
import sys, os, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fat16 import Fat16
from h4sim import H4
from symbols import load
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0

HERE = os.path.dirname(os.path.abspath(__file__))
LOADER = os.path.join(HERE, "..", "loader", "build", "bootsel.bin")
ELF = os.path.join(HERE, "..", "loader", "build", "bootsel.elf")

INDEX = ("# name     | file         | settings start | length  | version\n"
         "NanoVNA-D  | NANOVNAD.BIN | 0x08023800 | 0x1C800 | 1.2.52\n"
         "tinyPFA    | TINYPFA.BIN  | 0x08023800 | 0x1C800 | DMTD-0729\n"
         "DipStick   | DIPSTICK.BIN | 0x0802D800 | 0x12800 | DT-1.09\n"
         "NanoVNA-X  | NANOVNAX.BIN | 0x0801C800 | 0x23800 | 0.9.106\n")


def fw(size, tag):
    b = bytearray((i * 7 + tag) & 0xFF for i in range(size))
    b[0:8] = struct.pack("<II", 0x2000A000, 0x08004101)
    return bytes(b)


def card():
    f = Fat16(16)
    d = f.mkdir("FIRMWARE")
    f.add_file(d, "INDEX.TXT", INDEX.encode())
    f.add_file(d, "NANOVNAD.BIN", fw(12288, 3))
    f.add_file(d, "TINYPFA.BIN", fw(12288, 5))
    f.add_file(d, "DIPSTICK.BIN", fw(16384, 9))
    f.add_file(d, "NANOVNAX.BIN", fw(16384, 11))
    return f.finish()


def jog(*w):
    def fn(n):
        for a, b, held in w:
            if a <= n < b:
                return held
        return set()
    return fn


def shoot(name, jogfn, budget, stop_on=None, nth=1, preset=None):
    loader = open(LOADER, "rb").read()
    h = H4(loader, card(), jog=jogfn)
    if preset:
        for addr, data in preset:
            o = addr - 0x08000000
            h.flash[o:o + len(data)] = data
            h.uc.mem_write(addr, bytes(data))
    if stop_on:
        syms, _ = load(ELF)
        a = syms[stop_on]
        hits = [0]
        def cb(uc, addr, size, _):
            hits[0] += 1
            if hits[0] >= nth:
                uc.emu_stop()
        h.uc.hook_add(UC_HOOK_CODE, cb, begin=a, end=a)
    h.run(max_instr=budget)
    out = os.path.join(HERE, name)
    h.lcd.png(out)
    print("%-26s %s" % (name, out))
    return h


# 1. the menu, nothing chosen yet: hold the jog at power-on, then let go
shoot("screen-menu.png", jog((0, 6, {"up"})), 120_000_000)

# 2. same menu after jogging down twice
shoot("screen-menu-dipstick.png",
      jog((0, 6, {"up"}), (40, 48, {"down"}), (80, 88, {"down"})),
      200_000_000)

# 3. mid-write: stop a little way into the progress bar
shoot("screen-writing.png",
      jog((0, 6, {"up"}), (40, 70, {"push"})),
      400_000_000, stop_on="lcd_progress", nth=2)

# 4. an error: card present but no index on it
def bare_card():
    f = Fat16(16); f.mkdir("FIRMWARE"); return f.finish()
loader = open(LOADER, "rb").read()
h = H4(loader, bare_card(), jog=jog((0, 6, {"up"})))
h.run(max_instr=60_000_000)
h.lcd.png(os.path.join(HERE, "screen-error.png"))
print("%-26s %s" % ("screen-error.png", os.path.join(HERE, "screen-error.png")))

# 5. the menu with something already installed -- install first, then reboot
h1 = shoot("screen-_tmp.png", jog((0, 6, {"up"}), (40, 70, {"push"})), 600_000_000)
preset = [(0x08003800, bytes(h1.flash[0x3800:0x40000]))]
shoot("screen-menu-installed.png", jog((0, 6, {"up"})), 200_000_000, preset=preset)
# and with the installed entry NOT selected, so the yellow bar is obvious
shoot("screen-menu-installed-other.png",
      jog((0, 6, {"up"}), (40, 48, {"down"})), 300_000_000, preset=preset)
os.remove(os.path.join(HERE, "screen-_tmp.png"))
