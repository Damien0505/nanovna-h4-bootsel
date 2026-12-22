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
"""A partial NanoVNA-H4 (STM32F303CC) emulator, enough to run the boot selector.

Models: the flash controller (unlock / page erase / half-word program, with
erase-before-write enforced), RCC (so clock switching completes), GPIO, SPI1
with the LCD and the SD card both on the bus and selected by CS, an SPI-mode
SD card backed by a FAT16 image, the ST7796S far enough to capture what is
drawn, and the DWT cycle counter as a time base.

Not modelled: the RF front end (si5351, TLV320AIC3204), USB, DMA, interrupts.
Nothing in the boot selector uses them. This is for the loader, not for the
application firmwares.
"""
import struct, zlib
from unicorn import *
from unicorn.arm_const import *

FLASH_BASE, FLASH_SIZE = 0x08000000, 256 * 1024
RAM_BASE,   RAM_SIZE   = 0x20000000, 40 * 1024
CCM_BASE,   CCM_SIZE   = 0x10000000, 8 * 1024

FLASH_R = 0x40022000
RCC_R   = 0x40021000
GPIOA_R = 0x48000000
GPIOB_R = 0x48000400
SPI1_R  = 0x40013000
DAC_R   = 0x40007400           # DAC1; ch2 on PA5 is the LCD backlight
SYSCFG_R = 0x40010000          # MEM_MODE, for the ROM bootloader remap
SYSMEM, SYSMEM_SIZE = 0x1FFFD800, 0x2000   # STM32F303xC system memory
PPB     = 0xE0000000           # DWT, SCB, CoreDebug all live up here

SECTOR = 512
PAGE   = 0x800


# --------------------------------------------------------------- SD card
class SDCard:
    """SPI-mode SDHC card. Byte-exchange state machine."""

    def __init__(self, image):
        self.img = bytearray(image)
        self.out = []                 # queued response bytes
        self.cmd = []                 # command bytes being collected
        self.expect_acmd = False
        self.write_sector = None
        self.write_buf = bytearray()
        self.writes = 0
        self.reads = 0

    def _queue(self, *bs):
        for b in bs:
            if isinstance(b, (bytes, bytearray)):
                self.out.extend(b)
            else:
                self.out.append(b)

    def xfer(self, b):
        out = self.out.pop(0) if self.out else 0xFF

        # collecting a data block for CMD24?
        if self.write_sector is not None:
            if not self.write_buf and b == 0xFE:
                self.write_buf.append(b)
                return out
            if self.write_buf:
                self.write_buf.append(b)
                if len(self.write_buf) == 1 + SECTOR + 2:
                    off = self.write_sector * SECTOR
                    self.img[off:off + SECTOR] = self.write_buf[1:1 + SECTOR]
                    self.writes += 1
                    self.write_sector = None
                    self.write_buf = bytearray()
                    self._queue(0x05, 0x00, 0xFF)      # accepted, busy, ready
                return out

        if self.cmd or 0x40 <= b <= 0x7F:
            self.cmd.append(b)
            if len(self.cmd) == 6:
                self._command(self.cmd[0] & 0x3F,
                              struct.unpack(">I", bytes(self.cmd[1:5]))[0])
                self.cmd = []
        return out

    def _command(self, idx, arg):
        if idx == 0:                       # GO_IDLE_STATE
            self._queue(0x01)
        elif idx == 8:                     # SEND_IF_COND
            self._queue(0x01, 0x00, 0x00, 0x01, 0xAA)
        elif idx == 55:                    # APP_CMD
            self.expect_acmd = True
            self._queue(0x01)
        elif idx == 41:                    # (A)CMD41 SEND_OP_COND
            self.expect_acmd = False
            self._queue(0x00)              # ready straight away
        elif idx == 58:                    # READ_OCR -- CCS set = SDHC
            self._queue(0x00, 0xC0, 0xFF, 0x80, 0x00)
        elif idx == 16:                    # SET_BLOCKLEN
            self._queue(0x00)
        elif idx == 17:                    # READ_SINGLE_BLOCK
            off = arg * SECTOR
            data = bytes(self.img[off:off + SECTOR]).ljust(SECTOR, b"\x00")
            self.reads += 1
            self._queue(0x00, 0xFE, data, 0x00, 0x00)
        elif idx == 24:                    # WRITE_BLOCK
            self.write_sector = arg
            self._queue(0x00)
        elif idx == 12:
            self._queue(0x00)
        else:
            self._queue(0x04)              # illegal command


# ------------------------------------------------------------------- LCD
class LCD:
    """ST7796S: tracks the address window and captures RAMWR pixels."""
    W, H = 480, 320

    def __init__(self):
        self.fb = bytearray(self.W * self.H * 2)
        self.cmd = None
        self.args = []
        self.x0 = self.y0 = self.x1 = self.y1 = 0
        self.px = self.py = 0
        self.in_ramwr = False
        self.hi = None
        self.cmds = []

    def byte(self, b, is_cmd):
        if is_cmd:
            self.cmd = b
            self.args = []
            self.in_ramwr = (b == 0x2C)
            if self.in_ramwr:
                self.px, self.py, self.hi = self.x0, self.y0, None
            self.cmds.append(b)
            return
        if self.in_ramwr:
            if self.hi is None:
                self.hi = b
            else:
                self._pixel(self.hi, b)
                self.hi = None
            return
        self.args.append(b)
        if self.cmd == 0x2A and len(self.args) == 4:
            self.x0 = self.args[0] << 8 | self.args[1]
            self.x1 = self.args[2] << 8 | self.args[3]
        elif self.cmd == 0x2B and len(self.args) == 4:
            self.y0 = self.args[0] << 8 | self.args[1]
            self.y1 = self.args[2] << 8 | self.args[3]

    def _pixel(self, hi, lo):
        if 0 <= self.px < self.W and 0 <= self.py < self.H:
            o = (self.py * self.W + self.px) * 2
            self.fb[o] = hi
            self.fb[o + 1] = lo
        self.px += 1
        if self.px > self.x1:
            self.px = self.x0
            self.py += 1

    def png(self, path):
        rows = []
        for y in range(self.H):
            row = bytearray([0])
            for x in range(self.W):
                o = (y * self.W + x) * 2
                v = self.fb[o] << 8 | self.fb[o + 1]
                row += bytes(((v >> 11 & 0x1F) << 3,
                              (v >> 5 & 0x3F) << 2,
                              (v & 0x1F) << 3))
            rows.append(bytes(row))
        raw = zlib.compress(b"".join(rows), 9)

        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data
                    + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

        with open(path, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\n")
            f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", self.W, self.H, 8, 2, 0, 0, 0)))
            f.write(chunk(b"IDAT", raw))
            f.write(chunk(b"IEND", b""))


# ------------------------------------------------------------------- MCU
class H4:
    def __init__(self, loader_bin, sd_image, app_stub=None,
                 jog=(), cyc_per_read=720, trace=False):
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        self.uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M4)
        self.trace = trace
        self.log = []

        self.flash = bytearray(b"\xFF" * FLASH_SIZE)
        self.flash[:len(loader_bin)] = loader_bin
        if app_stub:
            o = 0x4000
            self.flash[o:o + len(app_stub)] = app_stub

        self.uc.mem_map(FLASH_BASE, FLASH_SIZE)
        self.uc.mem_map(RAM_BASE, RAM_SIZE)
        self.uc.mem_map(CCM_BASE, CCM_SIZE)
        # The ROM bootloader.  Only the vector table matters: entry points at
        # a halt instruction, so reaching it is observable and goes no further.
        self.uc.mem_map(SYSMEM, SYSMEM_SIZE)
        self.uc.mem_write(SYSMEM, struct.pack('<II', 0x20001258, SYSMEM + 0x201))
        self.uc.mem_write(SYSMEM + 0x200, b'\xfe\xe7')      # b .

        self.uc.mem_write(FLASH_BASE, bytes(self.flash))

        # peripheral state
        self.fl = {0x00: 0x30, 0x04: 0, 0x0C: 0, 0x10: 0x80, 0x14: 0}  # CR locked
        self.rcc = {}
        self.gpio = {GPIOA_R: dict(MODER=0xA8000000, ODR=0, PUPDR=0x64000000),
                     GPIOB_R: dict(MODER=0x00000280, ODR=0, PUPDR=0x00000100)}
        self.spi = {0x00: 0, 0x04: 0, 0x08: 0, 0x0C: 0}
        self.spi_rxne = False      # set by a transfer, cleared by a DR read
        self.spi_bytes = 0
        self.cyccnt = 0
        self.cyc_per_read = cyc_per_read
        self.vtor = 0
        # jog may be a set (held for the whole run) or a callable taking the
        # number of IDR reads so far and returning the set held just then.
        self.jog = jog
        self.idr_reads = 0

        self.sd = SDCard(sd_image)
        self.lcd = LCD()
        self.erases = 0
        self.programs = 0
        self.pg_errors = 0
        self.app_entered = False
        self.app_pc = 0
        self.blocks = 0
        self.dac = {}
        self.rom_entered = False
        self.reset_requested = False
        self.backlight = None      # DHR12R2 value, None if never lit

        for base, size in ((FLASH_R, 0x400), (RCC_R, 0x400),
                           (GPIOA_R, 0x400), (GPIOB_R, 0x400),
                           (SPI1_R, 0x400), (DAC_R, 0x400),
                           (SYSCFG_R, 0x400)):
            self.uc.mmio_map(base, size, self._rd, base, self._wr, base)
        self.uc.mmio_map(PPB, 0x100000, self._ppb_rd, None, self._ppb_wr, None)

        # Programming must go through the flash controller, so intercept
        # stores into the flash range and apply the controller's rules.
        self.uc.hook_add(UC_HOOK_MEM_WRITE, self._flash_write,
                         begin=FLASH_BASE, end=FLASH_BASE + FLASH_SIZE - 1)
        # Block-level, not instruction-level: a per-instruction Python hook
        # costs more than everything else in the emulator put together.
        self.uc.hook_add(UC_HOOK_BLOCK, self._block, begin=FLASH_BASE,
                         end=FLASH_BASE + FLASH_SIZE - 1)
        # Separately scoped: execution leaving flash for the ROM bootloader is
        # a successful outcome, not a fault, so it needs observing too.
        self.uc.hook_add(UC_HOOK_BLOCK, self._block, begin=SYSMEM,
                         end=SYSMEM + SYSMEM_SIZE - 1)
        if trace:
            self.uc.hook_add(UC_HOOK_CODE, self._code, begin=FLASH_BASE,
                             end=FLASH_BASE + FLASH_SIZE - 1)
        self.uc.hook_add(UC_HOOK_MEM_UNMAPPED, self._unmapped)

    # ------------------------------------------------------------- tracing
    def _block(self, uc, addr, size, _):
        self.blocks += 1
        if SYSMEM <= addr < SYSMEM + SYSMEM_SIZE:
            self.rom_entered = True
            uc.emu_stop()
            return
        if addr >= FLASH_BASE + 0x4000:
            self.app_entered = True
            self.app_pc = addr
            uc.emu_stop()

    def _code(self, uc, addr, size, _):
        self.log.append("pc=0x%08X" % addr)

    def _unmapped(self, uc, access, addr, size, value, _):
        self.log.append("UNMAPPED %s 0x%08X size=%d pc=0x%08X"
                        % ("write" if access in (UC_MEM_WRITE_UNMAPPED,) else "read",
                           addr, size, uc.reg_read(UC_ARM_REG_PC)))
        uc.emu_stop()
        return False

    # -------------------------------------------------------- flash array
    def _flash_write(self, uc, access, addr, size, value, _):
        """Enforce: PG must be set, and the target must be erased."""
        if not (self.fl[0x10] & (1 << 0)):        # CR.PG
            self.fl[0x0C] |= 1 << 2               # SR.PGERR
            self.pg_errors += 1
            uc.mem_write(addr, b"\xFF" * size)
            return
        off = addr - FLASH_BASE
        old = self.flash[off:off + size]
        if any(b != 0xFF for b in old):
            self.fl[0x0C] |= 1 << 2
            self.pg_errors += 1
            uc.mem_write(addr, bytes(old))
            return
        self.flash[off:off + size] = value.to_bytes(size, "little")
        self.programs += 1

    # ------------------------------------------------------------ MMIO r/w
    def _rd(self, uc, offset, size, base):
        if base == SPI1_R:                         # hottest: check first
            if offset == 0x08:
                return 0x0002 | (0x0001 if self.spi_rxne else 0)
            if offset == 0x0C:
                self.spi_rxne = False
                return self.spi[0x0C]
            return self.spi.get(offset, 0)

        if base == FLASH_R:
            if offset == 0x0C:
                return self.fl[0x0C]
            return self.fl.get(offset, 0)

        if base == DAC_R:
            return self.dac.get(offset, 0)

        if base == RCC_R:
            v = self.rcc.get(offset, 0)
            if offset == 0x00:                     # CR: report everything ready
                v |= 0x00000002                    # HSIRDY
                if v & (1 << 16): v |= 1 << 17     # HSEON  -> HSERDY
                if v & (1 << 24): v |= 1 << 25     # PLLON  -> PLLRDY
                return v
            if offset == 0x04:                     # CFGR: SWS mirrors SW
                return (v & ~0x0C) | ((v & 0x03) << 2)
            if offset == 0x20:                     # BDCR
                if v & (1 << 0): v |= 1 << 1       # LSEON  -> LSERDY
                return v
            if offset == 0x24:                     # CSR
                if v & (1 << 0): v |= 1 << 1       # LSION  -> LSIRDY
                return v
            return v

        if base in self.gpio:
            g = self.gpio[base]
            if offset == 0x10:                     # IDR
                v = 0xFFFF
                if base == GPIOA_R:
                    self.idr_reads += 1
                    held = (self.jog(self.idr_reads) if callable(self.jog)
                            else self.jog)
                    # Model the switch electrically rather than assuming a
                    # polarity.  On this board PA0..PA3 close to VCC, so a
                    # closed contact reads 1 and an open one reads whatever
                    # the configured internal pull says.  Getting the pull
                    # wrong therefore makes pressed and released identical,
                    # which is precisely the hardware failure -- so the model
                    # reproduces it instead of hiding it.
                    pupdr = g.get('PUPDR', 0)
                    for bit, nm in ((0, 'button'), (1, 'up'),
                                    (2, 'push'), (3, 'down')):
                        pull = (pupdr >> (bit * 2)) & 3
                        level = 1 if nm in held else (1 if pull == 1 else 0)
                        v = (v | (1 << bit)) if level else (v & ~(1 << bit))
                return v
            if offset == 0x14:
                return g['ODR']
            return g.get({0x00: 'MODER', 0x0C: 'PUPDR'}.get(offset, ''), 0)

        if base == SPI1_R:
            if offset == 0x08:                     # SR
                # TXE always (the FIFO is never backed up here); RXNE only
                # while an exchanged byte is waiting; BSY never, because a
                # transfer completes within the DR write. Getting RXNE wrong
                # hangs spi_drain(), which is correct code on real silicon.
                return 0x0002 | (0x0001 if self.spi_rxne else 0)
            if offset == 0x0C:                     # DR
                self.spi_rxne = False
                return self.spi[0x0C]
            return self.spi.get(offset, 0)
        return 0

    def _wr(self, uc, offset, size, value, base):
        if base == SPI1_R:                         # hottest: check first
            if offset == 0x0C:
                self.spi[0x0C] = self._spi_byte(value & 0xFF)
                self.spi_rxne = True
                self.spi_bytes += 1
                return
            self.spi[offset] = value
            return

        if base == RCC_R and offset == 0x1C:       # APB1ENR
            # DAC1EN is bit 29.  Clearing it stops the DAC driving PA5, so the
            # panel goes dark however recently DHR12R2 was written -- the exact
            # trap the loader's own handover fell into.
            if not (value & (1 << 29)):
                self.backlight = None
            self.rcc[offset] = value
            return

        if base == DAC_R:
            self.dac[offset] = value
            # DHR12R2 drives PA5.  Only count it as lit if channel 2 is
            # actually enabled, so EN2 missing still reads as a dark panel.
            if offset == 0x14 and (self.dac.get(0x00, 0) & (1 << 16)):
                self.backlight = value & 0xFFF
            return

        if base == FLASH_R:
            if offset == 0x04:                     # KEYR
                self.fl[0x04] = value
                if value == 0xCDEF89AB:
                    self.fl[0x10] &= ~0x80         # unlock
                return
            if offset == 0x0C:                     # SR: write-1-to-clear
                self.fl[0x0C] &= ~value
                return
            if offset == 0x10:                     # CR
                self.fl[0x10] = value
                if (value & (1 << 1)) and (value & (1 << 6)):   # PER | STRT
                    page = self.fl[0x14] & ~(PAGE - 1)
                    off = page - FLASH_BASE
                    if 0 <= off < FLASH_SIZE:
                        self.flash[off:off + PAGE] = b"\xFF" * PAGE
                        uc.mem_write(page, b"\xFF" * PAGE)
                        self.erases += 1
                    self.fl[0x0C] |= 1 << 5        # EOP
                return
            self.fl[offset] = value
            return

        if base == RCC_R:
            if offset in (0x20, 0x24):
                # LSERDY / LSIRDY are read-only, and the firmware reaches them
                # with a read-modify-write, so mask them out of what is stored
                # for the same reason as CR below.
                self.rcc[offset] = value & ~(1 << 1)
                return
            if offset == 0x00:
                # HSIRDY(1), HSERDY(17) and PLLRDY(25) are read-only. A
                # read-modify-write of CR reads them back as set, so storing
                # them would latch "ready" forever and hang the clock-off
                # waits in jump_to_app(). The loader is right; the model was
                # wrong.
                value &= ~((1 << 1) | (1 << 17) | (1 << 25))
            self.rcc[offset] = value
            return

        if base in self.gpio:
            g = self.gpio[base]
            if offset == 0x18:                     # BSRR
                g['ODR'] |= value & 0xFFFF
                g['ODR'] &= ~((value >> 16) & 0xFFFF)
                return
            if offset == 0x14:
                g['ODR'] = value
                return
            g[{0x00: 'MODER', 0x0C: 'PUPDR'}.get(offset, 'x')] = value
            return

        if base == SPI1_R:
            if offset == 0x0C:                     # DR write = one exchange
                self.spi[0x0C] = self._spi_byte(value & 0xFF)
                self.spi_rxne = True
                self.spi_bytes += 1
                return
            self.spi[offset] = value
            return

    def _spi_byte(self, b):
        odr = self.gpio[GPIOB_R]['ODR']
        sd_cs  = (odr >> 11) & 1
        lcd_cs = (odr >> 6) & 1
        if sd_cs == 0:
            return self.sd.xfer(b)
        if lcd_cs == 0:
            self.lcd.byte(b, ((odr >> 7) & 1) == 0)   # CD low = command
            return 0xFF
        return 0xFF

    # --------------------------------------------------------- PPB (DWT etc)
    def _ppb_rd(self, uc, offset, size, _):
        addr = PPB + offset
        if addr == 0xE0001004:                      # DWT_CYCCNT
            self.cyccnt = (self.cyccnt + self.cyc_per_read) & 0xFFFFFFFF
            return self.cyccnt
        if addr == 0xE000ED08:
            return self.vtor
        if addr == 0xE000ED00:
            return 0x410FC241                       # CPUID: Cortex-M4
        return 0

    def _ppb_wr(self, uc, offset, size, value, _):
        addr = PPB + offset
        if addr == 0xE0001004:
            self.cyccnt = value
        elif addr == 0xE000ED08:
            self.vtor = value
        elif addr == 0xE000ED0C:                   # AIRCR
            # NVIC_SystemReset(): VECTKEY 0x05FA + SYSRESETREQ.  The loader
            # uses this instead of jumping after a flash, so that the menu
            # path and the fast path share one handover.
            if (value >> 16) == 0x05FA and (value & (1 << 2)):
                self.reset_requested = True
                uc.emu_stop()

    # ------------------------------------------------------------------ run
    def run(self, max_instr=2_000_000_000):
        sp, pc = struct.unpack("<II", bytes(self.flash[:8]))
        self.uc.reg_write(UC_ARM_REG_SP, sp)
        try:
            self.uc.emu_start(pc | 1, 0, 0, max_instr)
            if self.app_entered:
                return "jumped to app at 0x%08X" % self.app_pc
            if self.reset_requested:
                return "requested a system reset"
            if self.rom_entered:
                return "entered the ROM bootloader"
            return "halted at pc=0x%08X (instruction budget or stop)" % \
                   self.uc.reg_read(UC_ARM_REG_PC)
        except UcError as e:
            return "UcError: %s at pc=0x%08X" % (e, self.uc.reg_read(UC_ARM_REG_PC))
