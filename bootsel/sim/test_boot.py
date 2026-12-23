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
"""Emulated boot-selector tests. Run: python test_boot.py"""
import sys, os, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fat16 import Fat16
from boot import Run, jog_script, crc32, parse_state, HERE

APP_BASE = 0x08004000
PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print("    [%s] %s%s" % ("ok" if cond else "FAIL", name,
                             ("  -- " + detail) if detail and not cond else ""))


def make_fw(size, entry=0x08004101):
    body = bytearray((i * 7 + 3) & 0xFF for i in range(size))
    body[0:8] = struct.pack("<II", 0x2000A000, entry)
    return bytes(body)


def card_with(files, index):
    f = Fat16(16)
    d = f.mkdir("FIRMWARE")
    f.add_file(d, "INDEX.TXT", index.encode("ascii"))
    for n, data in files:
        f.add_file(d, n, data)
    return f.finish()


# jog: a LEVER held at power-on opens the menu -- the centre press is reserved
# for DFU and is tested separately.  Note the menu is edge-triggered, so the
# lever still held on entry is ignored until released, which is the point.
MENU_THEN_PICK = jog_script((0, 6, {"up"}), (40, 70, {"push"}))
PICK_SECOND    = jog_script((0, 6, {"up"}), (40, 48, {"down"}), (80, 110, {"push"}))
HOLD_CENTRE    = jog_script((0, 3, {"push"}))


def t_fresh_install():
    print("\n=== fresh install onto a blank slot ===")
    fw = make_fw(8192)
    card = card_with([("TESTFW.BIN", fw)],
                     "# name | file | settings start | settings length\n"
                     "TestFW | TESTFW.BIN | 0x08023800 | 0x1C800\n")
    r = Run(card, MENU_THEN_PICK, label="fresh install").go().report()
    h = r.h
    check("no die()", r.died is None, repr(r.died))
    # After a flash the loader resets instead of jumping, so that the menu
    # path and the fast path share one handover.  t_fast_path() runs on the
    # flash this leaves behind and is what proves the application is entered.
    check("requested a system reset", h.reset_requested)
    check("did not jump directly", not h.app_entered)
    # A drawn screen on an unlit panel looks identical to a dead board; that
    # is how the first hardware boot of the loader presented.  PA5 is DAC1
    # channel 2, so "did it draw?" and "is it visible?" are separate questions.
    check("backlight lit for the menu", h.backlight is not None,
          "DAC ch2 never written with EN2 set")
    check("backlight at firmware default", h.backlight == 3010,
          str(h.backlight))
    check("slot holds the image byte for byte",
          bytes(h.flash[0x4000:0x4000 + len(fw)]) == fw)
    check("no program errors", h.pg_errors == 0, str(h.pg_errors))
    st = parse_state(h.flash)
    check("state magic", st["magic"] == 0x53425645, hex(st["magic"]))
    check("state name", st["name"] == "TestFW", st["name"])
    check("state image_len", st["image_len"] == len(fw), str(st["image_len"]))
    check("state image_crc", st["image_crc"] == crc32(fw),
          "%08X vs %08X" % (st["image_crc"], crc32(fw)))
    check("state settings range", st["set_start"] == 0x08023800
          and st["set_len"] == 0x1C800)
    check("erased the whole app region, not just the image",
          h.erases >= (0x40000 - 0x4000) // 0x800,
          "%d pages" % h.erases)
    return h, fw


def t_fast_path(prev_flash, fw):
    """Second power-on, nothing held: must boot without touching the card."""
    print("\n=== warm boot, nothing held (fast path) ===")
    card = card_with([("TESTFW.BIN", fw)],
                     "TestFW | TESTFW.BIN | 0x08023800 | 0x1C800\n")
    preset = [(0x08003800, bytes(prev_flash[0x3800:0x4000])),
              (0x08004000, bytes(prev_flash[0x4000:0x40000]))]
    r = Run(card, jog_script(), flash_preset=preset, label="warm boot").go().report()
    h = r.h
    check("no die()", r.died is None, repr(r.died))
    check("jumped to the app", h.app_entered)
    check("did not read the card at all", h.sd.reads == 0, "%d reads" % h.sd.reads)
    check("did not erase anything", h.erases == 0, "%d pages" % h.erases)
    check("did not program anything", h.programs == 0, "%d" % h.programs)
    check("never lit the panel", len(h.lcd.cmds) == 0, "%d cmds" % len(h.lcd.cmds))
    # Nothing is lit on the fast path, and nothing can be: ChibiOS's
    # hal_lld_init() does rccResetAPB1(0xFFFFFFFF), which resets DAC1 and
    # drops the lamp before the application's ui_init() sets it.
    check("never turned the backlight on", h.backlight is None,
          str(h.backlight))


def t_corrupt_slot(prev_flash, fw):
    """A slot that fails its CRC must fall back to the menu, not boot."""
    print("\n=== warm boot with a corrupted slot ===")
    card = card_with([("TESTFW.BIN", fw)],
                     "TestFW | TESTFW.BIN | 0x08023800 | 0x1C800\n")
    broken = bytearray(prev_flash[0x4000:0x40000])
    broken[0x400] ^= 0xFF                       # one flipped byte
    preset = [(0x08003800, bytes(prev_flash[0x3800:0x4000])),
              (0x08004000, bytes(broken))]
    r = Run(card, MENU_THEN_PICK, flash_preset=preset,
            label="corrupt slot").go().report()
    h = r.h
    check("no die()", r.died is None, repr(r.died))
    check("noticed and re-read the card", h.sd.reads > 0)
    check("requested a system reset", h.reset_requested)
    check("reflashed", h.programs > 0)
    check("slot repaired", bytes(h.flash[0x4000:0x4000 + len(fw)]) == fw)
    check("requested a system reset", h.reset_requested)


def t_no_index():
    print("\n=== card with no INDEX.TXT ===")
    f = Fat16(16); f.mkdir("FIRMWARE")
    r = Run(f.finish(), MENU_THEN_PICK, label="no index").go().report()
    check("died with a clear message", r.died is not None and "INDEX" in r.died,
          repr(r.died))
    check("did not jump", not r.h.app_entered)


def t_bad_index_lines():
    print("\n=== index with comments, CRLF, and malformed lines ===")
    fw = make_fw(4096)
    index = ("# a comment\r\n"
             "\r\n"
             "garbage with no bars\r\n"
             "Bad | BAD.BIN | 0x00001000 | 0x100\r\n"   # out of flash: reject
             "Good | TESTFW.BIN | 0x08023800 | 0x1C800\r\n")
    card = card_with([("TESTFW.BIN", fw)], index)
    r = Run(card, MENU_THEN_PICK, label="messy index").go().report()
    h = r.h
    check("no die()", r.died is None, repr(r.died))
    check("requested a system reset", h.reset_requested)
    st = parse_state(h.flash)
    check("picked the one valid entry", st["name"] == "Good", st["name"])
    check("rejected the out-of-range line", st["set_start"] == 0x08023800,
          hex(st["set_start"]))


def t_oversize_image():
    print("\n=== image too big for the slot ===")
    # settings start at 0x08008000 leaves only 16 KB of slot; offer 32 KB
    fw = make_fw(32768)
    card = card_with([("BIG.BIN", fw)],
                     "Big | BIG.BIN | 0x08008000 | 0x1000\n")
    r = Run(card, MENU_THEN_PICK, label="oversize").go().report()
    check("refused it", r.died is not None, repr(r.died))
    check("did not jump", not r.h.app_entered)
    check("left the slot blank",
          all(b == 0xFF for b in r.h.flash[0x4000:0x5000]))


def t_centre_enters_dfu():
    print("\n=== centre press at power-on hands over to the ROM ===")
    fw = make_fw(8192)
    card = card_with([("TESTFW.BIN", fw)],
                     "# name | file | settings start | settings length\n"
                     "TestFW | TESTFW.BIN | 0x08023800 | 0x1C800\n")
    r = Run(card, HOLD_CENTRE, label="centre -> DFU").go().report()
    h = r.h
    check("no die()", r.died is None, repr(r.died))
    check("entered the ROM bootloader", h.rom_entered)
    check("did not enter the app", not h.app_entered)
    # It must bail out before touching anything: this is the escape hatch used
    # when the rest of the loader is suspect.
    check("never read the card", h.sd.reads == 0, "%d reads" % h.sd.reads)
    check("never lit the panel", h.backlight is None, str(h.backlight))
    check("erased nothing", h.erases == 0, "%d pages" % h.erases)


def t_set_name_collision():
    """Two menu names alike in their first 8 characters must not share a .SET.

    "NanoVNA-D" and "NanoVNA-X" both cut to "NanoVNA-", and the loader used to
    name the settings backup from the menu name: one file served both, so
    whichever was left last won and the other was restored from a file holding
    another firmware's settings region.  The backup is named from the image
    file now, which the index already keeps distinct.
    """
    print("\n=== two entries alike in 8 characters keep separate .SET files ===")
    fw_d = make_fw(8192)
    fw_x = make_fw(12288)
    index = ("# name | file | settings start | settings length\n"
             "NanoVNA-D | NANOVNAD.BIN | 0x08023800 | 0x1C800\n"
             "NanoVNA-X | NANOVNAX.BIN | 0x0801C800 | 0x23800\n")
    files = [("NANOVNAD.BIN", fw_d), ("NANOVNAX.BIN", fw_x)]

    # First selection: NanoVNA-D, so there is a firmware to save on the way out.
    first = Run(card_with(files, index), MENU_THEN_PICK,
                label="install NanoVNA-D").go().report()
    st = parse_state(first.h.flash)
    check("state records the image file", st["file"] == "NANOVNAD.BIN", st["file"])
    check("state keeps the menu name as written", st["name"] == "NanoVNA-D", st["name"])

    # Second selection: NanoVNA-X.  On the way out the loader saves NanoVNA-D's
    # settings region, and that file is the one that used to collide.
    preset = [(0x08003800, bytes(first.h.flash[0x3800:0x4000])),
              (0x08004000, bytes(first.h.flash[0x4000:0x40000]))]
    second = Run(card_with(files, index), PICK_SECOND, flash_preset=preset,
                 label="switch to NanoVNA-X").go().report()
    check("no die()", second.died is None, repr(second.died))
    st2 = parse_state(second.h.flash)
    check("state now records the second image file",
          st2["file"] == "NANOVNAX.BIN", st2["file"])

    # The card itself: FAT 8.3 directory entries are the name padded to 8 then
    # the extension padded to 3, so the written name is readable in the image.
    img = bytes(second.h.sd.img)
    check("saved NanoVNA-D's settings as NANOVNAD.SET",
          b"NANOVNADSET" in img)
    check("wrote no NANOVNA-.SET", b"NANOVNA-SET" not in img)
    check("the card was written", second.h.sd.writes > 0,
          "%d writes" % second.h.sd.writes)

def main():
    h, fw = t_fresh_install()
    t_fast_path(h.flash, fw)
    t_corrupt_slot(h.flash, fw)
    t_no_index()
    t_bad_index_lines()
    t_oversize_image()
    t_centre_enters_dfu()
    t_set_name_collision()
    print("\n================ %d passed, %d failed" % (len(PASS), len(FAIL)))
    for f in FAIL:
        print("   FAILED: %s" % f)
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
