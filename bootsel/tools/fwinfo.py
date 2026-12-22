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
"""Work out a NanoVNA-D-derived firmware's flash layout from its sources.

The settings region is the number a human gets wrong, and getting it wrong is
not a cosmetic error: the loader uses it both as the ceiling for the firmware
image and as the byte range it copies to the card and back, so a value that is
too high lets an image overwrite calibration *and* saves the wrong bytes.
One implementation, used by both verify.py and add-firmware.sh.

Two different anchors are in the wild:

  * NanoVNA-D, tinyPFA and DipStick pack the region against the *top* of flash,
    so its start is FLASH_TOTAL_SIZE minus everything stored in it.
  * NanoVNA-X pins it instead to its own FLASH_CALIBRATION_SECTOR_START, which
    is 28 KB *below* where the top-anchored sum would put it, and keeps a
    separate sweep-state page up at the very last page of flash.

So the start is the lowest address the firmware persists anything to, and the
length always runs to the top of flash.  Running to the top costs only card
space for a region the firmware does not use, whereas stopping short of a page
the firmware does use loses it on every switch.
"""
import os, re, sys

FLASH_BASE = 0x08000000
APP_BASE = 0x08004000
SKIP_DIRS = ("ChibiOS", "third_party", "build", "tests", "FatFs", ".git")


def _find(tree, name, marker=None):
    """Locate a file by name, ignoring vendored trees. marker: text it holds."""
    direct = os.path.join(tree, name)
    if os.path.isfile(direct):
        return direct
    for root, dirs, files in os.walk(tree):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        if name in files:
            path = os.path.join(root, name)
            if marker is None:
                return path
            with open(path, encoding="utf-8", errors="replace") as fh:
                if marker in fh.read():
                    return path
    return None


def _layout_header(tree):
    """The header carrying the flash-layout defines, wherever the fork put it.

    NanoVNA-D keeps them in hardware.h at the root; NanoVNA-X moved them to
    include/driver/stm32_peripherals.h.  Search by content, not by name.
    """
    path = _find(tree, "hardware.h", marker="FLASH_TOTAL_SIZE")
    if path:
        return path
    for root, dirs, files in os.walk(tree):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for fn in files:
            if not fn.endswith(".h"):
                continue
            p = os.path.join(root, fn)
            with open(p, encoding="utf-8", errors="replace") as fh:
                t = fh.read()
            if "FLASH_TOTAL_SIZE" in t and "SAVE_PROP_CONFIG_SIZE" in t:
                return p
    raise ValueError("no header defining FLASH_TOTAL_SIZE under %s" % tree)


def layout(tree):
    """Return {settings_start, settings_len, flash_total, savearea_max}."""
    path = _layout_header(tree)
    txt = open(path, encoding="utf-8", errors="replace").read()
    m = re.search(r"defined\(NANOVNA_F303\)(.*?)#else", txt, re.S)
    blk = m.group(1) if m else txt

    def val(key, default=None):
        mm = re.search(r"#define\s+%s\s+(.+)" % key, blk)
        if not mm:
            mm = re.search(r"#define\s+%s\s+(.+)" % key, txt)
        if not mm:
            return default
        v = mm.group(1).split("//")[0].split("/*")[0].strip()
        # C integer suffixes are not Python: 0x0801C800U evaluates to nothing
        # at all, and the quiet None it used to return sent NanoVNA-X's
        # calibration start silently back to the top-of-flash fallback.
        v = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]+\b", r"\1", v)
        # Macros used inside other macros' definitions.
        for macro, lit in (("FLASH_PAGESIZE", "0x800"),
                           ("FLASH_START_ADDRESS", "0x08000000"),
                           ("FLASH_TOTAL_SIZE", "(256*1024)")):
            if macro != key:
                v = re.sub(r"\b%s\b" % macro, lit, v)
        try:
            return eval(v)
        except Exception:
            return default

    total = val("FLASH_TOTAL_SIZE")
    cfg = val("SAVE_CONFIG_SIZE")
    prop = val("SAVE_PROP_CONFIG_SIZE")
    slots = val("SAVEAREA_MAX")
    results = val("DT_RESULTS_SIZE", 0) or 0
    if None in (total, cfg, prop, slots):
        raise ValueError("could not read the layout defines from %s" % path)

    top = FLASH_BASE + total
    stored = cfg + results + slots * prop

    # Where the fork anchors the region.  If it names its own calibration
    # sector, believe that over the top-of-flash sum: NanoVNA-X's sector stops
    # 28 KB short of the top, so the sum would put the start 28 KB too high and
    # the loader would hand that space to the image.
    cal_start = val("FLASH_CALIBRATION_SECTOR_START")
    cal_size = val("FLASH_CALIBRATION_SECTOR_SIZE")
    if cal_start is not None and cal_size is not None:
        start = cal_start + cal_size - stored
    else:
        start = top - stored

    # A fork may also keep a page outside that region -- NanoVNA-X puts its
    # sweep state in the very last page of flash.  Anything persisted below the
    # start we have must pull it down, or it is lost on every switch.
    pagesize = val("FLASH_PAGESIZE", 0x800)
    for name in ("SWEEP_STATE_ADDR",):
        addr = val(name)
        if addr is not None and FLASH_BASE < addr < start:
            start = addr - (addr % pagesize)

    if not (FLASH_BASE < start < top):
        raise ValueError("computed a settings start of 0x%08X, which is not "
                         "inside flash -- check %s" % (start, path))

    # Always to the top of flash: see the module docstring.
    return dict(settings_start=start,
                settings_len=top - start,
                flash_total=total,
                savearea_max=slots)


def version(tree):
    """Best-effort firmware version. Returns '' if nothing convincing."""
    # A VERSION file is authoritative where one exists: NanoVNA-X generates
    # its version header from it at build time, so main.c has no literal.
    vf = os.path.join(tree, "VERSION")
    if os.path.isfile(vf):
        v = open(vf, encoding="utf-8", errors="replace").read().strip()
        if v:
            return v.splitlines()[0].strip()
    path = _find(tree, "main.c")
    if not path:
        return ""
    try:
        txt = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return ""
    # DipStick names its own edition; prefer that over the base it forked from
    m = re.search(r'"[^"]*edition\s+(DT-[0-9.]+)', txt)
    if m:
        return m.group(1)
    for m in re.finditer(r'^\s*#define\s+VERSION\s+"([^"]+)"', txt, re.M):
        if m.group(1) != "unknown":
            return m.group(1)
    return ""


if __name__ == "__main__":
    tree = sys.argv[1]
    what = sys.argv[2] if len(sys.argv) > 2 else "all"
    lay = layout(tree)
    if what == "settings_start":
        print("0x%08X" % lay["settings_start"])
    elif what == "settings_len":
        print("0x%X" % lay["settings_len"])
    elif what == "version":
        print(version(tree))
    else:
        print("settings_start 0x%08X" % lay["settings_start"])
        print("settings_len   0x%X (%d B)" % (lay["settings_len"], lay["settings_len"]))
        print("app_space      %d B" % (lay["settings_start"] - APP_BASE))
        print("cal_slots      %d" % lay["savearea_max"])
        print("version        %s" % (version(tree) or "(none found)"))
