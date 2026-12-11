# Boot selector firmware

Bare metal, no ChibiOS, no interrupts. Lives in the first 16 KB of flash;
applications are relinked to `0x08004000` by `../tools/relink.sh`.

## Measured footprint

Built with Arm GNU 14.2.Rel1 at `-Os`:

| | used | available |
|---|---|---|
| loader flash | **10,788 B** | 14,336 B (`0x08000000`-`0x08003800`) |
| state page | 1 page | 2,048 B (`0x08003800`-`0x08004000`) |
| main SRAM | 612 B | 40 KB |
| CCM SRAM | 4,448 B | 8 KB |

3,548 bytes of flash spare. The 4 KB streaming buffer and the parsed index live
in CCM (`.ccm`), so they cost no main RAM -- which matters because the
application firmwares use essentially all 40 KB and the loader shares nothing
with them.

The biggest single contributors are `f_open` (964 B), `mount_volume` (528 B) and
`f_write` (378 B): FatFs is most of the loader.

## Files

| File | What |
|---|---|
| `loader.ld` | 14 KB code region, 2 KB state page, RAM, CCM |
| `startup.c` | vector table (SP, reset, fault trap), `.data`/`.bss` init, DWT on |
| `board.h` | H4 pin map and flash layout |
| `hal.c` | 72 MHz clock tree, GPIO, SPI1, DWT time base |
| `lcd.c` | ST7796S init (verbatim from NanoVNA-D) + 6x8 text, progress bar |
| `font6x8.c` | generated 96-glyph font, 480 B |
| `sd.c` | SPI-mode SD card, ported from NanoVNA-D's `lcd.c` |
| `flashprog.c` | erase/program with error checking, CRC32 |
| `fatfs/` | FatFs with the loader's own `ffconf.h` |
| `diskio.c` | FatFs to `sd.c` |
| `main.c` | boot logic, index parsing, settings swap, menu, jump |

## Deliberate differences from the NanoVNA-D originals

- **`flashprog.c`** fixes a masking bug in the reference `flash.c`
  (`while (FLASH->SR == FLASH_SR_BSY)` compares the whole register, so it drops
  out early as soon as EOP or an error bit is set alongside BSY), checks PGERR
  and WRPERR, and takes `uint32_t` sizes -- the original's `uint16_t` caps a
  transfer at 64 KB and DipStick's image is 141 KB.
- **`sd.c`** drops DMA and the read-path CRC16. A corrupt image is caught by the
  whole-image CRC32 instead, which is the stronger check. Reads are
  single-block (CMD17) throughout: slightly slower, but it removes the
  CMD18/CMD12 abort path, which is where SPI-mode multi-block goes wrong.
- **`fatfs/`** is a local copy because the tree's `ff.h` hard-codes
  `ffconf_303.h`. The loader runs no LFN, no exFAT, `FF_FS_MINIMIZE 2`
  (hence `INDEX.TXT` instead of directory listing) and code page 437. The
  applications run LFN + exFAT + CP866; the loader must not inherit that, nor
  change when they are retuned.
- **No interrupts at all.** The time base is `DWT->CYCCNT`, so there is no
  SysTick to hand over and no vector table to keep live past the jump.

## Handing over to the application

`jump_to_app()` resets SPI1, returns the GPIO ports to their reset values,
clears the peripheral clock enables, and winds the clock tree back to HSI with
the PLL off before setting `SCB->VTOR`, loading MSP and branching. That is not
belt-and-braces: the applications' `__early_init` calls ChibiOS
`stm32_clock_init`, which configures HSE and the PLL from scratch and does not
expect to find them already running. tinyPFA's own notes describe the same
requirement for its ROM DFU handoff.

## Building

```bash
export PATH="/f/Github/NanoVNA-H4/toolchain/bin:$PATH"
make            # build/bootsel.bin, .elf, .map, .lst
make size       # footprint against the 14 KB budget
```

## Status

Builds and fits. Exercised in the emulator (`../sim/`) -- never yet run on
hardware.
