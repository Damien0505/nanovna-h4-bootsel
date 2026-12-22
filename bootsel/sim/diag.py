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
"""Diagnose a relinked application firmware under emulation.

The loader tests (test_boot.py) stop the moment control reaches the app slot,
because that is where the loader's job ends.  This tool carries on into the
application, which is what you need when a relinked firmware boots on the bench
and then does nothing.

Modes:
  trace   <tree>            run one firmware, report where it stops and why
  vtor    <tree>            log every write to SCB->VTOR, with the PC responsible
  compare <tree> <ref-bin>  run the relinked build and an unrelinked reference
                            under the same model and compare where they stop
  check                     regression: every firmware keeps VTOR at the slot base
  card    <FIRMWARE dir>    boot every .BIN on a prepared card and check it

"tree" is a key from FIRMWARES below.  Peripherals the loader never touches are
mapped as plain memory: straight-line init then proceeds, and a poll on a status
bit simply spins, which is itself a readable signal.

What this cannot tell you: anything involving interrupts, the si5351 or the
codec.  It found the CORTEX_VTOR_INIT bug because that one is visible as a
plain register write before any interrupt is needed.
"""
import io, os, struct, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from unicorn import *
from unicorn.arm_const import *
import h4sim
from h4sim import H4, FLASH_BASE

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
NM   = os.path.join(ROOT, "toolchain", "bin", "arm-none-eabi-nm.exe")
BASE = 0x08004000
VTOR_REG = 0xE000ED08

FIRMWARES = {
    "nanovna-d": ("work-nanovna-d/build/H4.bin", "work-nanovna-d/build/H4.elf"),
    "dipstick":  ("work-dipstick/build/H4.bin",  "work-dipstick/build/H4.elf"),
    "tinypfa":   ("work-tinypfa/build/ch.bin",   "work-tinypfa/build/ch.elf"),
    "nanovna-x": ("work-nanovna-x/build/H4-ZK.bin",  "work-nanovna-x/build/H4-ZK.elf"),
}

# Windows the application drives that the boot selector never does.
EXTRA = [(0x40000000, 0x10000), (0x40010000, 0x3000), (0x40014000, 0xC000),
         (0x40020000, 0x1000), (0x40023000, 0xD000),
         (0x48000800, 0x1800), (0x50000000, 0x1000)]


def symbols(elf):
    out = subprocess.run([NM, "-C", "-n", elf], capture_output=True, text=True).stdout
    syms = []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[1].lower() in "tw":
            try:
                syms.append((int(parts[0], 16), parts[2]))
            except ValueError:
                pass
    return syms


def whereis(syms, pc):
    best = None
    for addr, name in syms:
        if addr <= pc:
            best = (addr, name)
        else:
            break
    return "?" if not best else "%s+0x%X" % (best[1], pc - best[0])


class Diag(H4):
    """H4, but it follows control into the application instead of stopping."""

    def __init__(self, *a, **kw):
        self.want_trace = kw.pop("ring", False)
        self.ring, self.pc_counts, self.vtor_writes = [], {}, []
        super().__init__(*a, **kw)
        for base, size in EXTRA:
            try:
                self.uc.mem_map(base, size)
            except UcError:
                pass                      # already covered by an mmio window
        if self.want_trace:
            self.uc.hook_add(UC_HOOK_CODE, self._tracepc, begin=FLASH_BASE,
                             end=FLASH_BASE + h4sim.FLASH_SIZE - 1)

    def _block(self, uc, addr, size, _):
        self.blocks += 1
        if addr >= FLASH_BASE + 0x4000 and not self.app_entered:
            self.app_entered, self.app_pc = True, addr   # record, do not stop

    def _tracepc(self, uc, addr, size, _):
        self.ring.append(addr)
        if len(self.ring) > 400:
            self.ring.pop(0)
        self.pc_counts[addr] = self.pc_counts.get(addr, 0) + 1

    def _ppb_wr(self, uc, offset, size, value, _):
        if 0xE0000000 + offset == VTOR_REG:
            self.vtor_writes.append((uc.reg_read(UC_ARM_REG_PC), value))
        super()._ppb_wr(uc, offset, size, value, _)


def trampoline():
    return open(os.path.join(ROOT, "bootsel/trampoline/trampoline.bin"), "rb").read()


def boot(app_bin, ring=False, budget=3000000, loader=None):
    h = Diag(loader if loader is not None else trampoline(),
             b"\xFF" * (512 * 64),
             app_stub=app_bin if loader is None else None, ring=ring)
    res = h.run(max_instr=budget)
    return h, res


def resolve(key):
    if key not in FIRMWARES:
        sys.exit("unknown firmware %r; choose from %s"
                 % (key, ", ".join(sorted(FIRMWARES))))
    b, e = FIRMWARES[key]
    return os.path.join(ROOT, b), os.path.join(ROOT, e)


def mode_trace(key, budget):
    binp, elfp = resolve(key)
    syms = symbols(elfp)
    h, res = boot(open(binp, "rb").read(), ring=True, budget=budget)
    pc = h.uc.reg_read(UC_ARM_REG_PC)
    print("firmware      : %s (%d bytes)" % (key, os.path.getsize(binp)))
    print("result        : %s" % res)
    print("app entered   : %s at 0x%08X" % (h.app_entered, h.app_pc))
    print("final pc      : 0x%08X  %s" % (pc, whereis(syms, pc)))
    print("SCB->VTOR     : 0x%08X" % h.vtor)
    print("blocks        : %d   instrs: %d" % (h.blocks, sum(h.pc_counts.values())))
    print("\nhottest PCs (a spin loop shows up here):")
    for addr, n in sorted(h.pc_counts.items(), key=lambda kv: -kv[1])[:6]:
        print("  0x%08X  x%-9d %s" % (addr, n, whereis(syms, addr)))
    if h.log:
        print("\nemulator log (unmapped accesses and the like):")
        for line in h.log[-12:]:
            print(" ", line)


def mode_vtor(key, budget):
    binp, elfp = resolve(key)
    syms = symbols(elfp)
    h, res = boot(open(binp, "rb").read(), budget=budget)
    print("firmware  : %s" % key)
    print("result    : %s" % res)
    print("final VTOR: 0x%08X%s" % (h.vtor, "" if h.vtor == BASE else "   *** not the slot base ***"))
    print("\nwrites to SCB->VTOR:")
    for pc, val in h.vtor_writes:
        print("  pc=0x%08X <- 0x%08X   %s" % (pc, val, whereis(syms, pc)))
    if not h.vtor_writes:
        print("  (none)")


def mode_compare(key, refbin, budget):
    binp, elfp = resolve(key)
    a_h, a_res = boot(open(binp, "rb").read(), budget=budget)
    a_pc = whereis(symbols(elfp), a_h.uc.reg_read(UC_ARM_REG_PC))
    # The reference is unrelinked, so it boots straight from 0x08000000 with no
    # trampoline; its ELF sits beside its .bin.
    ref = os.path.abspath(refbin)
    refelf = os.path.splitext(ref)[0] + ".elf"
    b_h, b_res = boot(None, budget=budget, loader=open(ref, "rb").read())
    b_pc = whereis(symbols(refelf), b_h.uc.reg_read(UC_ARM_REG_PC))
    print("relinked   %-14s %-28s VTOR 0x%08X" % (key, a_pc, a_h.vtor))
    print("reference  %-14s %-28s VTOR 0x%08X"
          % (os.path.basename(ref), b_pc, b_h.vtor))
    print()
    print("same stopping symbol -- the model sees no difference" if a_pc == b_pc
          else "*** they diverge: that is where to look ***")


def mode_check(budget):
    print("%-12s %-9s %-12s %s" % ("firmware", "entered", "final VTOR", "writes"))
    print("-" * 70)
    bad = 0
    for key in FIRMWARES:
        binp, _ = resolve(key)
        if not os.path.exists(binp):
            print("%-12s (not built)" % key)
            bad += 1
            continue
        h, _ = boot(open(binp, "rb").read(), budget=budget)
        ok = h.vtor == BASE and h.app_entered
        bad += 0 if ok else 1
        print("%-12s %-9s 0x%08X %s  %s"
              % (key, "yes" if h.app_entered else "NO", h.vtor,
                 "" if ok else " ***", " ".join("0x%08X" % v for _, v in h.vtor_writes)))
    print()
    print("every firmware keeps VTOR at the slot base" if not bad
          else "*** %d firmware(s) wrong ***" % bad)
    return 1 if bad else 0


def mode_card(dirpath):
    """Boot each image on a prepared card.

    This is the last check before the loader writes one of these into the slot,
    and the only one that looks at the bytes that will actually be flashed
    rather than at a build tree.  The loader itself cannot tell a stock image
    from a relinked one -- it checks length and CRC32, not the link address.
    """
    import glob
    index = os.path.join(dirpath, "INDEX.TXT")
    declared = {}
    if os.path.exists(index):
        for line in io.open(index, encoding="utf-8", errors="replace"):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            f = [x.strip() for x in line.split("|")]
            if len(f) >= 2:
                declared[f[1].upper()] = f[0]

    # Case-insensitive filesystems match both globs against the same file, so
    # deduplicate on the normalised path rather than listing everything twice.
    found = glob.glob(os.path.join(dirpath, "*.BIN")) + \
            glob.glob(os.path.join(dirpath, "*.bin"))
    images = sorted({os.path.normcase(os.path.abspath(f)): f
                     for f in found}.values())
    if not images:
        sys.exit("no .BIN files in %s" % dirpath)

    print("%-14s %-10s %-9s %-12s %s"
          % ("file", "bytes", "entered", "final VTOR", "declared as"))
    print("-" * 74)
    bad = 0
    for img in images:
        data = open(img, "rb").read()
        name = os.path.basename(img)
        msp, reset = struct.unpack_from("<II", data, 0)
        h, _ = boot(data)
        problems = []
        if not (0x20000000 <= msp <= 0x2000A000):
            problems.append("MSP 0x%08X not in RAM" % msp)
        if not (BASE <= (reset & ~1) < BASE + len(data)):
            problems.append("reset 0x%08X outside the slot -- stock image?" % reset)
        if not h.app_entered:
            problems.append("never reached the slot")
        if h.vtor != BASE:
            problems.append("VTOR 0x%08X (CORTEX_VTOR_INIT missing?)" % h.vtor)
        if name.upper() not in declared:
            problems.append("not named in INDEX.TXT")
        bad += 1 if problems else 0
        print("%-14s %-10d %-9s 0x%08X   %s"
              % (name, len(data), "yes" if h.app_entered else "NO", h.vtor,
                 declared.get(name.upper(), "-")))
        for prob in problems:
            print("                 !! %s" % prob)
    print()
    print("card looks good" if not bad else "*** %d image(s) with problems ***" % bad)
    return 1 if bad else 0


def main():
    args = sys.argv[1:]
    if not args:
        sys.exit(__doc__)
    mode, rest = args[0], args[1:]
    budget = 3000000
    if mode == "trace":
        mode_trace(rest[0], budget)
    elif mode == "vtor":
        mode_vtor(rest[0], budget)
    elif mode == "compare":
        mode_compare(rest[0], rest[1], budget)
    elif mode == "check":
        sys.exit(mode_check(budget))
    elif mode == "card":
        sys.exit(mode_card(rest[0]))
    else:
        sys.exit(__doc__)


main()
