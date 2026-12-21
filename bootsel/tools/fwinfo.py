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

The settings region is the number a human gets wrong: it is computed from the
*top* of flash out of several #defines, and the three firmwares disagree.
One implementation, used by both verify.py and add-firmware.sh.
"""
import os, re, sys

FLASH_BASE = 0x08000000
APP_BASE = 0x08004000


def layout(tree):
    """Return {settings_start, settings_len, flash_total, savearea_max}."""
    path = os.path.join(tree, "hardware.h")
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
        try:
            return eval(v.replace("FLASH_PAGESIZE", "0x800"))
        except Exception:
            return default

    total = val("FLASH_TOTAL_SIZE")
    cfg = val("SAVE_CONFIG_SIZE")
    prop = val("SAVE_PROP_CONFIG_SIZE")
    slots = val("SAVEAREA_MAX")
    results = val("DT_RESULTS_SIZE", 0) or 0
    if None in (total, cfg, prop, slots):
        raise ValueError("could not read the layout defines from %s" % path)

    full = cfg + results + slots * prop
    return dict(settings_start=FLASH_BASE + total - full,
                settings_len=full,
                flash_total=total,
                savearea_max=slots)


def version(tree):
    """Best-effort firmware version. Returns '' if nothing convincing."""
    try:
        txt = open(os.path.join(tree, "main.c"), encoding="utf-8",
                   errors="replace").read()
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
