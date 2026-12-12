# Relink experiment — results

Date: 2026-12-11. Toolchain: Arm GNU 14.2.Rel1 (`F:\Github\NanoVNA-H4\toolchain`).
Host: GNU Make 3.81 under Git Bash (worked unmodified for all three trees).

**Verdict: the relocation assumption the whole boot-selector design rests on
holds. All three firmwares relink to a non-zero base and build clean.**

## What was tested

The design needs each firmware moved off `0x08000000` so a boot selector can
live in the first sectors. Two changes per tree (`bootsel/tools/relink.sh`):

1. `NANOVNA_STM32_F303/STM32F303xC.ld`: `flash0` org `0x08000000` -> `0x08004000`,
   length reduced by the 16 KB the loader takes.
2. `NANOVNA_STM32_F303/board.c`, first statement of `__early_init()`:
   `*((volatile uint32_t *)0xE000ED08U) = 0x08004000U;  /* SCB->VTOR */`

## Stock baselines (built here, for reference)

| Firmware | text | data | bss | .bin |
|---|---|---|---|---|
| NanoVNA-D (DiSlord, master) | 89,532 | 652 | 40,720 | **90,184 B** |
| DipStick (HamRadioDude) | 143,640 | 680 | 40,696 | **144,320 B** |
| tinyPFA (erikkaashoek, `DMTD`) | 95,864 | 732 | 40,640 | **96,596 B** |

NanoVNA-D's 90,184 B matches the official v1.2.46 release .bin (90,076 B) to
within compiler-version noise, so the build is representative.

## Relinked results — all verified by `bootsel/tools/verify.py`

| Firmware | image | image end | its settings start | headroom | cal slots |
|---|---|---|---|---|---|
| NanoVNA-D | 90,200 B | `0x0801A058` | `0x08023800` | 38,824 B | 7 |
| DipStick | 144,336 B | `0x080273D0` | `0x0802D800` | 25,648 B | 7 |
| tinyPFA | 96,612 B | `0x0801B964` | `0x08023800` | 32,412 B | 7 |

Checks that passed for all three:

- `vectors` section VMA = `0x08004000` (was `0x08000000`), size `0x1A0` (416 B,
  104 entries) — so VTOR needs 512-byte alignment, and `0x08004000` is fine.
- Reset vector `0x080041A1` (was `0x080001A1`) — exactly +0x4000.
- Initial MSP `0x20000100` unchanged, correctly still in RAM.
- The VTOR store compiles to `str.w r2, [r3, #0xd08]` with `r3 = 0xE000E000`,
  i.e. `0xE000ED08`, loading the literal `0x08004000`. Present in all three.
- No absolute reference anywhere into the loader region `0x08000000`-`0x08003FFF`.
  (One apparent hit in DipStick at `0x0800ED58` was chased down and is constant
  data inside `dt_build_model`: byte-identical in the stock and relinked builds,
  whereas a relocated pointer would have shifted by 0x4000.)
- No image overlaps its own settings region.
- Cost of the patch: **+16 bytes** of flash per firmware.

## The important correction to the original design

I had assumed the settings region would have to be unified across the three
firmwares, costing NanoVNA-D and tinyPFA some of their 7 calibration slots.
**That is not necessary.** A firmware's settings region address is computed from
the *top* of flash (`FLASH_START + FLASH_TOTAL_SIZE - SAVE_FULL_AREA_SIZE`), so
it does not move when the code is relocated. Each firmware therefore keeps its
native layout:

```
0x08000000  loader                 16 KB
0x08004000  app slot               (per-firmware length)
            NanoVNA-D code ends 0x0801A058   settings 0x08023800 (113.5 KB, 7 slots)
            tinyPFA   code ends 0x0801B964   settings 0x08023800 (113.5 KB, 7 slots)
            DipStick  code ends 0x080273D0   settings 0x0802D800 ( 74 KB, 7 slots)
0x08040000  end
```

Consequences:

- `flash0` length is **per firmware**, not a fixed number: original length minus
  the loader size (142k -> 126k for NanoVNA-D and tinyPFA, 182k -> 166k for
  DipStick). `relink.sh` now derives this automatically.
- Nobody loses a calibration slot. The patch stays two mechanical lines.
- The loader cannot assume one fixed settings range. It needs the range per
  image, so each image on the card gets a small manifest beside it
  (`/FIRMWARE/<name>.MAN`) giving its settings start and length. That is also
  what makes adding a fourth firmware later a card-only operation.
- Total flash occupancy, worst case (DipStick): 236,496 of 262,144 B = 90.2%.

## Why a bootloader rather than self-reflashing from the running firmware

The alternative design — have each firmware stage the next image from SD and
overwrite itself — is dead on this hardware. Measured bss is ~40.7 KB of the
40 KB SRAM, and tinyPFA's own notes put free RAM at **4,240 bytes**
(`__ram0_free__` in `build/ch.map`). There is nowhere near enough RAM to hold a
RAM-resident SPI + FatFs + flash-writer while the flash is being erased. The
loader, running before any application, has all 40 KB to itself.

## Build notes worth keeping

- DipStick is the size driver at 144 KB, 60% larger than NanoVNA-D. Relinking
  leaves it 25 KB of growth room; it had 41 KB before. If it outgrows that, drop
  the loader to 8 KB (`relink.sh <tree> 0x08002000`) for 8 KB back.
- tinyPFA's `DMTD` branch does not compile with GCC 14: `main.c:1093`
  assigns `phase_t *` to `phase_t (*)[7]`, which GCC 14 makes an error.
  Built here with `-Wno-incompatible-pointer-types` added to the tree's own
  flags; upstream pins GCC 11.3.1. Its `-Og` was left alone, as its `CLAUDE.md`
  requires.
- `cp -r` of an already-built tree gives every file the same mtime, so `make`
  reports success without rebuilding and you silently verify the old binary.
  Caught it here only because `verify.py` checks the reset vector. Always
  `rm -rf build` after copying a tree.
- tinyPFA sets `SCB->VTOR` itself inside `__early_init` when handing off to the
  ROM DFU bootloader. The injected write runs first and does not interfere.

## Next step

Write the loader. The pieces all exist in the NanoVNA-D tree and need
assembling into 16 KB: `flash_erase_pages()` / `flash_program_half_word_buffer()`
(`NANOVNA_STM32_F303/flash.c`), SD-over-shared-SPI `disk_read()` and
`SD_CS_LOW/HIGH` (`lcd.c`), FatFs, and the ST7796S text primitives.
`ui.c`'s existing `__SD_CARD_DUMP_FIRMWARE__` ("DUMP FIRMWARE") already writes a
flash image out to the card, which is the inverse operation and a working model
for the SD side.

---

# Emulation results

Date: 2026-12-11. The real `bootsel.bin` run on the partial STM32F303 emulator
in `bootsel/sim` (Unicorn + hand-written peripheral models).
**31 checks, 0 failures.** Still never run on hardware.

| Case | What it proves |
|---|---|
| fresh install onto a blank slot | erases 241 pages (the whole app region, not just the image), writes the image byte for byte, writes a valid state page with the right name, length, CRC32 and settings range, sets VTOR and jumps to `0x08004100` |
| warm boot, nothing held | jumps with **0** card reads, 0 erases, 0 programs and the panel never lit -- the fast path really is free |
| warm boot, one byte flipped in the slot | CRC mismatch detected, card re-read, slot reflashed and repaired, then booted |
| card with no `INDEX.TXT` | stops with `no /FIRMWARE/INDEX.TXT` on screen, does not jump |
| index with comments, CRLF and malformed lines | skips them, rejects a line whose settings range falls outside flash, picks the one valid entry |
| image too big for the slot | refused before erasing; slot left blank |

The corrupt-slot case also exercised the settings path: 232 sector writes, i.e.
the outgoing firmware's calibration area being saved to the card before the
slot was overwritten.

## Two bugs found -- both in the emulator, not the loader

Worth recording, because this is the failure mode to expect from hand-written
peripheral models: the model is guilty until proven otherwise.

1. **`spi_drain()` hung.** The model reported `SPI_SR_RXNE` permanently set, so
   the FIFO-drain loop could never exit. On silicon `RXNE` is transfer-driven.
2. **`jump_to_app()` hung waiting for the PLL to stop.** The model let the
   read-only `HSIRDY`/`HSERDY`/`PLLRDY` bits be *written*. A read-modify-write
   of `RCC->CR` reads them back as set, so storing them latched "ready" forever
   and `while (RCC->CR & RCC_CR_PLLRDY)` never cleared. Masking those bits on
   write fixed it.

Fixing (2) and moving the SPI case to the front of the MMIO dispatch took the
first test case from 219 s to 17 s.

## What this does and does not establish

Covered: the flash state machine, erase-before-write, the index parser against
malformed input, CRC verification and recovery, the settings save/restore path,
FatFs over a real FAT16 image through an SPI-mode SD card, the ST7796S command
stream, and the clock-tree teardown before the jump.

Not covered: SD card timing and real-card quirks, display panel behaviour,
contention on the shared SPI bus under DMA, power-loss mid-write, and whether
a relinked firmware actually runs once jumped into. Those need the hardware.

## End to end with the real images

`bootsel/sim/test_realcard.py` takes a card built by `tools/add-firmware.sh`
and boots it, using the actual relinked firmwares rather than small stand-ins.

Card: `NANOVNAD.BIN` 90,200 B, `TINYPFA.BIN` 96,612 B, `DIPSTICK.BIN` 144,336 B,
plus the generated `INDEX.TXT`. Selecting DipStick, the largest:

```
result      : jumped to app at 0x080041A0
flash erases: 241 pages   programs: 72,192 halfwords   PGERR: 0
sd          : 291 sector reads
chose       : DipStick
slot == file: True          crc matches file: True
settings    : 0x0802D800 +0x12800
PASS
```

`0x080041A0` is DipStick's own reset handler, so the emulator executed the
real relinked firmware's first instructions rather than a stub. 72,192
half-word programs is the full 141 KB image written and read back clean.

What this still does not establish is that DipStick *runs* past those first
instructions: the emulator has no si5351, no codec and no interrupts, so the
application initialises into nothing. Only hardware answers that.
