# NanoVNA-H4 SD-card boot selector — design

Status: relink test PASSED for all four firmwares, and all four run on
hardware -- see RESULTS.md.
Measured, not estimated: all four were built here with Arm GNU 14.2.
All addresses/sizes below were read out of the actual sources, not estimated.

## Hardware facts (NanoVNA-H4, HW v4.3/v4.4)

| Item | Value |
|---|---|
| MCU | STM32F303CCT6, Cortex-M4F @72 MHz |
| Flash | 256 KB, single bank, 2 KB pages |
| RAM | 40 KB (0x20000000) + 8 KB CCM (0x10000000) |
| LCD | ST7796S 480x320, SPI |
| SD | microSD, SPI mode, **shares the LCD SPI bus**, CS = PB11 (`GPIOB_SD_CS`) |
| Recovery | ROM DFU in system memory, not erasable; BOOT0 -> Vdd forces it |

Flash timing (STM32F303 datasheet): half-word program 53.5 us typ,
2 KB page erase 20-40 ms.

## The constraint that drives everything

The SD card is on SPI and is not memory-mapped; the M4 cannot execute from it.
So no firmware can ever *run* from the card. Images must be copied into
internal flash before they run. This is a **stage-and-reflash** loader,
not an execute-in-place multiboot.

## Current flash usage of the four firmwares

Read from each tree's own board linker script and layout header -- which are not
in the same place in every fork; see the note on tree shape below.

| Firmware | code region (`flash0`) | settings region start | settings size | relinked .bin |
|---|---|---|---|---|
| NanoVNA-D v1.2.52 | 142 KB | `0x08023800` | 0x1C800 = 113.5 KB | 90,208 B |
| tinyPFA (`erikkaashoek/NanoVNA-D` branch `DMTD`) | 142 KB | `0x08023800` | 0x1C800 = 113.5 KB | 96,616 B |
| DipStick DT-2.01 (single part, `DT_SINGLE_PART=1`) | 182 KB | `0x0802D800` | 0x12800 = 74 KB | 161,304 B |
| NanoVNA-X 0.9.106 (ZK, `-Os`) | 114 KB | `0x0801C800` | 0x23800 = 142 KB | 98,076 B |

`DT_SINGLE_PART=1` is an upstream DipStick build option, off by default, which
upstream does not build or support: this project keeps it compiling. Without it
the H4 image is two parts around the stock calibration slot and cannot be
relinked; see [RESULTS.md](RESULTS.md).

DipStick is the size driver in absolute terms, 60% larger than NanoVNA-D. But
**NanoVNA-X is the tightest**: its settings region starts lowest, so it has only
100,352 bytes of app space and uses 98,076 of them. It does not fit at all at
the `-O2` upstream uses for F303.

**Tree shape is not a constant either.** NanoVNA-D, tinyPFA and DipStick keep
their board files in `NANOVNA_STM32_F303/` and their layout defines in
`hardware.h` at the root. NanoVNA-X keeps them in `boards/STM32F303/` and
`include/driver/stm32_peripherals.h`. The tooling locates both by content --
the `STM32F303xC.ld` that has a `board.c` beside it, and the header that
defines `FLASH_TOTAL_SIZE` -- rather than by path.

Settings layout differs per firmware (`SAVE_PROP_CONFIG_SIZE` is 0x4000 for
NanoVNA-D and tinyPFA, 0x2800 for DipStick, and DipStick adds a
`DT_RESULTS_SIZE` page). Their *structures* differ too, so one firmware
cannot read another's calibration data. Swapping firmware without handling
this would make each one see the other's data as corrupt.

## Memory map

A firmware's settings region is anchored to an absolute address, not to the end
of its code, so it does **not** move when the code is relocated. *How* it is
anchored varies by fork, and assuming otherwise was a real bug here:

- NanoVNA-D, tinyPFA and DipStick pack it against the **top of flash**
  (`FLASH_START + FLASH_TOTAL_SIZE - SAVE_FULL_AREA_SIZE`).
- NanoVNA-X pins it to its own `FLASH_CALIBRATION_SECTOR_START`, which is
  **28 KB below** where the top-anchored sum would put it, and keeps a separate
  sweep-state page in the last page of flash.

So the region's start is the **lowest address the firmware persists anything
to**, and its length always runs to the top of flash. `fwinfo.py` is the single
implementation; nothing should recompute this. Getting it too high destroys
calibration slot 0 while leaving the higher slots and the config block intact,
which reads as "calibration sometimes doesn't survive" and points nowhere near
an address. Each firmware therefore keeps its own native
settings layout and all 7 calibration slots; only the code moves.

```
0x08000000  +-------------------------------+
            |  boot selector         14 KB  |
0x08003800  +-------------------------------+
            |  selector state page    2 KB  |  live image id + CRC32
0x08004000  +-------------------------------+  <- every image links here
            |  application slot             |
            |                               |
            |  NanoVNA-D ends  0x0801A058   |
            |  tinyPFA   ends  0x0801B964   |
            |  DipStick  ends  0x080273D0   |
            +- - - - - - - - - - - - - - - -+
            |  settings (per firmware):     |
            |  NanoVNA-D / tinyPFA          |
            |      0x08023800, 113.5 KB     |
            |  DipStick                     |
            |      0x0802D800,  74 KB       |
0x08040000  +-------------------------------+
```

Worst-case occupancy is DipStick at 236,496 of 262,144 B (90.2%). Headroom
before each image would hit its own settings region: NanoVNA-D 38,824 B,
tinyPFA 32,412 B, DipStick 25,648 B.

Because the settings range differs per firmware, the loader cannot assume one
fixed range. Each image on the card carries a small manifest
(`/FIRMWARE/<name>.MAN`) giving its settings start and length, which is also
what makes adding a fourth firmware a card-only operation.

## Boot flow

1. Reset -> selector runs from `0x08000000`.
2. Read state page: which image id is currently in the app slot, and its CRC32.
3. If the jog switch is **not** held: CRC-check the app slot and jump.
   Normal boot cost is a CRC over 126 KB, a few ms. No reflash.
4. If held (or state page is blank/invalid): draw a text menu of `*.BIN`
   files found in `/FIRMWARE` on the card, pick with the jog wheel.
5. On a new selection:
   a. Copy the current settings region out to `/FIRMWARE/<current>.SET`,
      named after that firmware's **image file**, not its menu name: the
      menu name is free text and two entries may share their first 8
      characters, which once made two firmwares share one backup.
   b. Erase + program the app slot from the chosen `.BIN`.
   c. Restore `/FIRMWARE/<chosen>.SET` into the settings region if present,
      else erase it so the firmware initialises its own defaults.
   d. Write the new state page, verify, jump.

### Jump sequence

```c
uint32_t *app = (uint32_t *)0x08004000;
__disable_irq();
/* reset all peripherals the selector touched: SPI, GPIO, RCC */
SCB->VTOR = 0x08004000;
__set_MSP(app[0]);
((void(*)(void))app[1])();
```

## Changes needed in each firmware

Three, all mechanical, applied by `tools/relink.sh`:

1. `NANOVNA_STM32_F303/STM32F303xC.ld`: move `flash0` to `0x08004000` and
   reduce its length by the loader size. The length is **per firmware** --
   each tree's own original minus 16k (142k -> 126k for NanoVNA-D and tinyPFA,
   182k -> 166k for DipStick). `relink.sh` derives it automatically.
2. `NANOVNA_STM32_F303/board.c`, first line of `__early_init()`:
   `*((volatile uint32_t *)0xE000ED08U) = 0x08004000U;  /* SCB->VTOR */`
3. `Makefile`: `UDEFS+= -DCORTEX_VTOR_INIT=0x08004000U`

ChibiOS 4.0.0's `crt0_v7m.S` has no `CRT0_VTOR_INIT`, so VTOR must be set by
hand; `__early_init()` is where that goes, and a raw register write avoids any
CMSIS include dependency.

**Step 3 is the one that actually matters, and step 2 alone is not enough.**
ChibiOS's `port_init()`, reached from `chSysInit()`, does

```c
SCB->VTOR = CORTEX_VTOR_INIT;        /* chcore_v7m.h -- defaults to 0 */
```

which overwrites both step 2 and anything the loader set before jumping. At
0x08000000 that is invisible, because address 0 aliases to main flash and the
table is still right. Relocated, it aims the vector table at the loader, and
`chSysInit` enables SysTick immediately afterwards, so the first interrupt
vectors into whatever sits at the start of flash. The board comes up with its
backlight on, nothing drawn and nothing on USB.

This cost a full hardware debugging cycle to find (see RESULTS.md). Defining
`CORTEX_VTOR_INIT` also makes each firmware self-sufficient: it holds the right
vector table whether it was entered by the loader, by the trampoline, or
directly by the ROM bootloader. `bootsel/sim/diag.py check` regression-tests
every firmware it knows about.

All four firmwares are open source and are NanoVNA-D forks, so all four
take the same patch. A binary-only firmware could **not** be relocated —
absolute addresses are fixed at link time — which is why tinyPFA's source
mattering is load-bearing for this whole design.

## Switch cost

For a 90 KB image: 45 pages erase (0.9-1.8 s) + 45,038 half-words
(2.4 s) + SD read (~0.3 s) ~= 3.5-4.5 s. For DipStick's 144 KB:
71 pages (1.4-2.8 s) + 72,168 half-words (3.9 s) ~= 5.5-7 s.
A full 115 KB settings swap would add ~5 s each way, so only program pages
that are not blank — typical use is 1-2 cal slots, so real cost is ~1 s.
Expect **5-7 s to switch firmware**, and no cost at all on a normal boot.

Flash endurance is 10k cycles minimum; a few switches a week is nothing.

## Code that already exists and can be reused

| Need | Where |
|---|---|
| SD over shared SPI, `disk_read()` | `lcd.c` (NanoVNA-D), `SD_CS_LOW/HIGH` at line ~1200 |
| FatFs | `FatFs/` + `f_mount` usage in `main.c`, `vna_modules/vna_browser.c` |
| Flash erase/program | `NANOVNA_STM32_F303/flash.c`: `flash_erase_pages()`, `flash_program_half_word_buffer()` |
| Writing a flash image to SD | `ui.c` `__SD_CARD_DUMP_FIRMWARE__` ("DUMP FIRMWARE" menu) — the exact inverse op, already working |
| File picker UI | `vna_modules/vna_browser.c` |
| ST7796S text | `lcd.c` |

The selector is mostly assembly of existing, field-tested drivers. The
`DUMP FIRMWARE` feature also means the device can create the `.BIN` files on
the card itself.

## Risks

- **Bricking**: low. The ROM DFU bootloader cannot be erased; BOOT0 -> Vdd
  always recovers. Worst case is a USB reflash, i.e. where you started.
- **Power loss mid-write**: leaves an invalid app slot. The state page CRC
  catches it and the selector falls back to the menu.
- **Writing flash while executing from flash**: fine on F303 single bank;
  NanoVNA-D already does this for cal data.
- **14 KB selector budget**: FatFs + SPI + ST7796S text + CRC. Tight but
  plausible; `f_readdir` and long-filename support are the main cost.
  Going to a larger loader costs DipStick its growth room, so if 14 KB proves
  too tight the answer is 8.3-with-no-LFN FatFs, not a bigger loader.
- **DipStick growth room**: relinking leaves it 25 KB before it collides with
  its own settings region; it had 41 KB. If that becomes a problem, drop the
  loader to 8 KB (`relink.sh <tree> 0x08002000`).
- **SD/LCD bus sharing**: the selector must drive CS discipline itself.
  NanoVNA-D's code shows the working pattern.
