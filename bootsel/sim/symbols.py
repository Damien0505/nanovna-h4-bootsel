"""Read symbol addresses out of the loader ELF so the sim can name things."""
import os, subprocess

NM = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                  "..", "..", "toolchain", "bin", "arm-none-eabi-nm.exe")


def load(elf):
    out = subprocess.run([NM, "-n", elf], capture_output=True, text=True,
                         check=True).stdout
    syms, by_addr = {}, []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        addr, _kind, name = parts
        a = int(addr, 16)
        syms[name] = a
        by_addr.append((a, name))
    by_addr.sort()
    return syms, by_addr


def whereis(by_addr, addr):
    best = None
    for a, name in by_addr:
        if a <= addr:
            best = (a, name)
        else:
            break
    if not best:
        return "0x%08X" % addr
    return "%s+0x%X" % (best[1], addr - best[0])
