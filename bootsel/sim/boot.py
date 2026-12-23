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
"""Drive the boot selector in the emulator and report what happened.

Usage:  python boot.py [--real] [--trace]
          --real   use the three actual relinked firmware images (slow)
          --png    write what the panel was shown to screen-N.png
"""
import sys, os, struct, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fat16 import Fat16
from h4sim import H4, FLASH_BASE
from symbols import load, whereis
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_PC

HERE = os.path.dirname(os.path.abspath(__file__))
LOADER_BIN = os.path.join(HERE, "..", "loader", "build", "bootsel.bin")
LOADER_ELF = os.path.join(HERE, "..", "loader", "build", "bootsel.elf")
ART = os.path.join(HERE, "..", "artifacts")

APP_BASE = 0x08004000
STATE = 0x08003800


def crc32(data):
    crc = 0xFFFFFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ (0xEDB88320 if crc & 1 else 0)
    return crc ^ 0xFFFFFFFF


def cstr(uc, addr, limit=120):
    out = bytearray()
    for i in range(limit):
        b = uc.mem_read(addr + i, 1)[0]
        if not b:
            break
        out.append(b)
    return out.decode("latin1")


def parse_state(flash):
    """The loader's state page (state_t in loader/main.c).

    Offsets are spelled out rather than computed, so a change to state_t shows up
    here as a failing test instead of a silently misread page:

        0x00 magic, 0x04 version, 0x08 name[20], 0x1C file[13],
        (3 bytes of padding), 0x2C image_len, image_crc, set_start, set_len, crc
    """
    magic, version = struct.unpack_from("<II", flash, 0x3800)
    name = bytes(flash[0x3808:0x381C]).split(b"\x00")[0].decode("latin1")
    file = bytes(flash[0x381C:0x3829]).split(b"\x00")[0].decode("latin1")
    ln, crc, ss, sl, own = struct.unpack_from("<5I", flash, 0x382C)
    return dict(magic=magic, version=version, name=name, file=file,
                image_len=ln, image_crc=crc, set_start=ss, set_len=sl,
                own_crc=own)


def jog_script(*windows):
    def fn(n):
        for a, b, held in windows:
            if a <= n < b:
                return held
        return set()
    return fn


class Run:
    """One emulated power-on."""

    def __init__(self, card, jog, flash_preset=None, label=""):
        self.loader = open(LOADER_BIN, "rb").read()
        self.syms, self.by_addr = load(LOADER_ELF)
        self.h = H4(self.loader, card, jog=jog)
        if flash_preset:
            for addr, data in flash_preset:
                o = addr - FLASH_BASE
                self.h.flash[o:o + len(data)] = data
                self.h.uc.mem_write(addr, bytes(data))
        self.died = None
        self.label = label

        die = self.syms["die"]
        def on_die(uc, addr, size, _):
            self.died = cstr(uc, uc.reg_read(UC_ARM_REG_R0))
            uc.emu_stop()
        self.h.uc.hook_add(UC_HOOK_CODE, on_die, begin=die, end=die)

    def go(self, budget=300_000_000):
        t0 = time.time()
        self.result = self.h.run(max_instr=budget)
        self.secs = time.time() - t0
        return self

    def report(self):
        h = self.h
        print("--- %s" % (self.label or "run"))
        if self.died:
            print("    DIED: %r" % self.died)
        print("    result      : %s" % self.result)
        print("    app entered : %s" % h.app_entered)
        print("    VTOR        : 0x%08X" % h.vtor)
        print("    flash erases: %d pages   programs: %d halfwords   PGERR: %d"
              % (h.erases, h.programs, h.pg_errors))
        print("    sd           : %d sector reads, %d writes" % (h.sd.reads, h.sd.writes))
        print("    spi bytes    : %d" % h.spi_bytes)
        print("    emulated in  : %.1f s" % self.secs)
        if h.log:
            print("    log          : %s" % h.log[:4])
        return self
