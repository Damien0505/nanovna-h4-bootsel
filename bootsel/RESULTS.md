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

# Hardware results — 21 December 2026

First contact with the real device. The board arrived running **tinyPFA**, not
NanoVNA-D: factory build `v1.2.00-222-g99dcc92`, built 1 January 2024.

## What the device confirmed about itself

Two facts the whole flash map rests on, both now read off the hardware rather
than assumed:

```
info  ->  Platform: STM32F303xC Analog & DSP
          Architecture: ARMv7E-M  Core Variant: Cortex-M4F
          Version: ... [p:401, IF:24k, ADC:192k, Lcd:480x320]

DFU   ->  @Internal Flash  /0x08000000/128*0002Kg
```

`128*0002Kg` is 128 pages of 2 KB = **262,144 bytes**. The F303CC ships in
128 KB and 256 KB variants off the same die and ST only guarantees the first
128 KB on the cheaper one, so this was a must-check. It is the 256 KB part.

## Getting into DFU

The factory firmware offers no working software route. `reset dfu` dropped the
board off USB and brought it straight back still running tinyPFA — the F303
failure mode that this project's tinyPFA tree documents, where the
magic-word-plus-`NVIC_SystemReset()` trick works on F072 and silently returns
to the application here.

Two hardware routes work, and they are what the schematic predicts
(`Schematic_NanoVNA-H4_REV4_3.pdf`, which matches this board exactly):

- **P1** — a 2-pin header; `Boot0` is pin 44 of U4, behind `1N4148WS` (D2) and
  a 200 Ω series resistor (R9). Bridge it at power-on. Beware that `BAT1` is
  also a 2-pin connector; that one is the battery.
- **Holding the jog button down at power-on**, which needs no case opening and
  is what was actually used for most of this session.

The stock 256 KB was backed up before anything was written:
`backups/stock-h4-tinypfa-20261221.bin`, SHA-256 `b08008b4…0d36a95c`, verified
by finding its own version string at offset 0x138B4 and a sane MSP and reset
vector. **Its settings region is entirely 0xFF** — the unit shipped with no
saved configuration or calibration at all.

## Stage 1 failed, and why — `CORTEX_VTOR_INIT`

Trampoline at 0x08000000 plus relinked NanoVNA-D at 0x08004000 produced a dead
board: backlight on, nothing drawn, nothing on USB.

The flash was not at fault. Read back and compared byte-for-byte, the
trampoline matched exactly and all 90,200 bytes of the application matched
exactly, which also proves dfu-util 0.9 writes this part correctly.

The control test settled it. The *same source* and *same toolchain*, built
unrelinked and flashed at 0x08000000, came up immediately and reported itself
over USB. So the relocation was the only variable.

`bootsel/sim/diag.py vtor` found the cause by logging every write to
`SCB->VTOR`:

```
pc=0x08000010  <- 0x08004000   (the trampoline)
pc=0x0800646E  <- 0x08004000   __early_init+0x6
pc=0x080049DE  <- 0x00000000   chSysInit+0x26      <-- clears it
```

ChibiOS's `port_init()`, called from `chSysInit()`, does

```c
SCB->VTOR = CORTEX_VTOR_INIT;        /* chcore_v7m.h, defaults to 0x00000000 */
```

At 0x08000000 that is harmless, because address 0 aliases to main flash and the
table is still correct — which is exactly why nobody notices. Relocated, it
points the vector table at the loader, and `chSysInit` starts SysTick moments
later, so the first interrupt vectors into whatever happens to be at the start
of flash. The trampoline is 2 words of vector table followed by code, so the
fault handler is code too, and the part locks up before USB or the display ever
come up.

Setting `-DCORTEX_VTOR_INIT=0x08004000U` is the fix. It is ChibiOS's own
documented knob for precisely this situation, and it makes each firmware
self-sufficient rather than relying on whoever jumped to it. `relink.sh` now
applies it as step 3, and it is **not optional** — this is the single thing that
stood between a working relink and a dead board.

## Stage 1 passed

With the fix, on hardware:

| firmware | relinked size | result |
|---|---|---|
| NanoVNA-D 1.2.52 | 90,208 B | boots, sweeps, survives reset through the trampoline |
| DipStick DT-1.09 | 144,344 B | boots, sweeps, survives reset through the trampoline |
| tinyPFA | 96,616 B | built and emulator-clean; not yet flashed *(flashed later
the same day -- see Stage 2 below)* |

NanoVNA-D was confirmed by build timestamp (`Dec 21 2026 - 10:29:53`,
distinguishing it from the unrelinked control built at 10:20:04), then
soft-reset with `reset`, which re-enters through the reset vector and therefore
exercises the trampoline. It came back reporting the same build.

It also *works*, not merely boots — 401 of 401 S11 points non-zero, |S11|
0.54–0.74 with phase rotating smoothly from `(0.655, -0.006)` to
`(-0.084, -0.551)`, which is an unterminated port on an uncalibrated
instrument. That exercises the si5351, the mixer, the codec and the DSP. S21
read ≈0, correct with nothing between the ports. DipStick likewise returned
201 of 201 non-zero points.

## Software DFU from an application is unreliable here

NanoVNA-D's `reset dfu` worked repeatedly and was used to iterate without
touching the board. The identical code path in DipStick jumped into the ROM but
the ROM never enumerated, leaving a stale COM port and no DFU device — recovered
by a power cycle, nothing worse.

`boardDFUEnter()` in both trees only sets MSP and branches:

```c
void boardDFUEnter(void) {
  __set_MSP(*((uint32_t *)(STM32F303xC_SYSTEM_MEMORY)));
  ((void (*)(void))(*((uint32_t *)(STM32F303xC_SYSTEM_MEMORY + 4))))();
}
```

It leaves USB enabled and configured and the clock tree at 72 MHz. The tinyPFA
tree's own notes say the ROM's USB init assumes it starts from reset and lists
the full teardown needed — release the D+ pull-up with `usbDisconnectBus()`,
reset the APB peripherals, wind the clock back to HSI with the PLL off. That
explains why this path is marginal rather than broken: it works when the
leftover state happens not to matter.

Practical consequence: **do not rely on `reset dfu` as the escape hatch.** The
jog button at power-on is the one that always works.

## Still open

Stages 2 and 3 need the card populated with `/FIRMWARE/`, and the card was in
the device for this session, so neither was attempted. The stock firmware did
mount it and read its directory (`sd_list *` returned `SYSTEM~1`), which
exercises the same SPI-mode path the loader's own SD code is ported from — the
top item on the risk list, now much less worrying.

# Stage 2 on hardware -- 21 December 2026

The loader runs on the device. First boot showed the menu, read `INDEX.TXT`
off the card, flashed the chosen firmware and jumped; later boots took the
fast path. All three relinked firmwares have now run on hardware -- tinyPFA
was selected from the menu and came up as `Build Time: Dec 21 2026 - 10:47:44`,
matching `TINYPFA.BIN` on the card.

Three bugs, found in this order. None of them could have been found in
emulation as the emulator stood, and two of them the emulator actively
endorsed.

## 1. A perfect screen on an unlit panel

Symptom: power on, *nothing* -- not even a backlight. Different from the
Stage 1 failure, which had the backlight on.

The loader had no backlight code at all. On this board the LCD backlight is
**PA5 driven by DAC1 channel 2**, not a GPIO:

    NANOVNA_STM32_F303/board.h:  * PA5 - lcd backlight (analog out)
    ui.c: static void lcd_setBrightness(uint16_t b) {
            dac_setvalue_ch2(700 + b*(4000-700)/100); }

`DEFAULT_BRIGHTNESS` is 70, so 70 -> 3010 counts; `backlight_init()` now
matches that exactly, so the loader's screen is the same brightness as the
firmware's. It is called just before `lcd_init()` and *not* in `gpio_init()`,
so a fast-path boot never blinks the lamp on before handing over.

This also explains the Stage 1 symptom in retrospect: the application showed a
lit backlight because ChibiOS's `halInit()` -> `boardInit()` configures PA5
before `chSysInit()` hung it. The loader never got one because it never asked.

The emulator modelled the display controller but not the lamp, so a drawn
screen and an invisible screen were the same thing to it. `test_boot.py` now
asserts the backlight value on the menu path and asserts it stays off on the
fast path.

## 2. The jog switch closes to VCC, not to ground

Symptom: menu on screen, three entries correct, but the jog would not move the
selection.

The pin numbers were right (`BUTTON=0, LEVER1=1, PUSH=2, LEVER2=3`, matching
the reference). The polarity was wrong in both halves:

    board.h:  PIN_PUPDR_PULLDOWN(0) | PULLDOWN(1) | PULLDOWN(2) | PULLDOWN(3)
    ui.c:     button_set = (last_button ^ cur_button) & cur_button;   /* HIGH */

Pull-**down**, active-**high**. The loader had pull-up and active-low, so the
lever lines sat high and stayed high when closed -- indistinguishable, forever.

The emulator had the same assumption hard-coded: `v = 0xFFFF  # all pulled up
/ released`, clearing bits when held. It was not merely silent about the bug,
it enforced it. The model now derives the idle level from the configured
`PUPDR` and drives a closed contact to 1, so a wrong pull makes pressed and
released identical in emulation too. Verified by reintroducing the bug: the
suite stops passing.

The switch is a K1-1502SA-04 (Korean Hroparts Elec). Which rail the common
sits on is a board decision, not a datasheet one, so `board.h` is the
authority here.

## 3. The gesture that opened the menu also dismissed it

Symptom: holding the jog left or right reached the menu; holding the centre
press did not.

Not a hardware quirk. `held_at_boot()` accepted the centre press as "show me
the menu", then `menu()` drew one frame and read that same *still-held* press
as "select". `sel` starts at the installed firmware, so it instantly
re-selected it and booted. The menu really did appear -- for about 10 ms.

`menu()` is now edge-triggered, with every previous state seeded as pressed so
anything still held from the boot gesture must be released before it counts.

`MENU_THEN_PICK` in `test_boot.py` held `push` at boot and the suite passed
anyway: on a blank slot the instant selection happened to land on the entry
the test expected. The test and the loader were wrong in the same direction,
which is the failure mode worth remembering -- a test written from the same
mental model as the code cannot contradict it.

## Added as a result: the loader's own DFU escape hatch

The centre press at power-on now hands over to the ROM bootloader, checked as
the first thing `loader_main()` does, before `clock_init()`. Confirmed on
hardware: a DFU device enumerates and no serial port appears.

Caveat worth stating: this cannot be *proved* from outside, because the
applications also check a button at boot and enter DFU themselves -- that is
most likely the route originally found with the factory firmware. On a
fast-path boot both produce a DFU device and USB cannot distinguish them. What
the emulator does prove is that the loader's path reaches the ROM without
reading the card, lighting the panel or erasing anything. The reason to have
it anyway: the applications' check only helps when there is a working
application in the slot.

`wait_release()` is now bounded at 2 s. A line that reads stuck-pressed could
otherwise wedge the loader on the menu with DFU the only way out -- which is
exactly how the reintroduced bug behaved when testing point 2.

## Checks

| check | result |
|---|---|
| card written to the real SD card, hashes vs staging | 4/4 match, cache flushed |
| `diag.py card` against the card itself | pass, all three enter the slot, VTOR `0x08004000` |
| loader rebuilt from clean | 11,524 B of 14,336 (80.4%) |
| `test_boot.py` | **40 passed, 0 failed** (was 31; +3 backlight, +6 DFU) |
| `verify.py` | `PROBLEMS: none` |
| flash readback vs `bootsel.bin` | byte-exact |
| hardware: menu, card read, flash, jump | pass |
| hardware: fast path | pass, no menu, no card read |
| hardware: relinked tinyPFA from the menu | pass, build 10:47:44 |
| hardware: centre press -> DFU | pass, DFU enumerated, no serial port |

## Stage 3 and the tinyPFA dark screen -- 21 December 2026

**Calibration survives a round trip.** Calibrated NanoVNA-D, switched away,
switched back, and the calibration returned intact. That was the design's one
remaining load-bearing claim with no hardware evidence, and the settings
save/restore path is what it rests on.

### tinyPFA came up dark on battery

Symptom: with the loader taking the fast path into tinyPFA, nothing on the
display on battery. Plug USB in and it lights -- and **it stays lit after USB
is unplugged again**. NanoVNA-D and DipStick are fine on battery.

That last detail is the diagnosis. Software driving the panel dark and then
being rescued by a USB event cannot explain a backlight that persists once
USB is removed; nothing writes the DAC on a USB unplug. It is the LED boost
converter needing a stiffer rail to *start* than to keep *running*. USB gives
it that; the cell does not. tinyPFA evidently asks for a brightness low enough
to sit below the start threshold, where the other two do not.

Ruled out along the way:

- **Not a flat battery.** `vbat` reads 4194 mV -- though note that was
  measured with USB connected, so it is the charger's constant-voltage limit
  rather than the cell's own health, and is weaker evidence than it looks.
- **Not a missing brightness call.** tinyPFA defines `__LCD_BRIGHTNESS__`,
  calls `dac_init()`, and `ui_init()` ends with
  `lcd_setBrightness(config._brightness)`. No USB gating anywhere in the boot
  path.
- **Not cross-firmware backup corruption.** This was a real suspicion and
  worth recording: `update_backup_data()` packs brightness into *RTC backup
  registers*, which survive both a power cycle and a reflash, and which the
  loader does not manage. The only validity guard on restore is
  `if (bk.v != 0)` -- no checksum. So an incoming firmware reads the outgoing
  one's bits with its own field layout. Checked all three: the `backup_0`
  layouts are byte-identical (`points:9, bw:9, id:4, leveler:3,
  brightness:7`), so brightness transfers faithfully. **The hazard is still
  real for any fork that changes that layout**, and the loader's
  flash-settings save/restore does nothing about it.

### Fix: the loader starts the converter before handing over

`backlight_init()` now runs *before* the fast-path jump, not after it. Once
the converter is oscillating the application's own DAC value keeps it going,
whatever that value is -- which is exactly what the "stays lit after unplug"
behaviour demonstrates.

This costs a fast-path boot nothing: the application lights the panel about
100 ms later anyway, so there is no visible blink. It also means the screen
confirms the board is alive even when the application never gets that far --
which would have made the Stage 1 and Stage 2 failures quicker to tell apart,
since "backlight on, nothing drawn" and "no backlight at all" were the two
symptoms that distinguished them.

**Correction, same evening: tinyPFA's brightness reads 70%, identical to the
other two.** So the brightness theory is wrong -- all three write DAC 3010.
And the first attempt at the loader-side fix did nothing on hardware, for a
reason that had nothing to do with tinyPFA: `jump_to_app()` does
`RCC->APB1ENR = 0`, which clears `DAC1EN`, and `GPIOA->MODER = 0xA8000000`,
which returns PA5 to a digital input. The loader lit the panel and then
switched it off again microseconds later, before the application started. The
fix was never actually exercised.

The handover now preserves both -- `RCC->APB1ENR = RCC_APB1ENR_DAC1EN` and PA5
left analog -- and the emulator models `DAC1EN` being cleared as the panel
going dark, so this class is caught. Verified by reintroducing
`RCC->APB1ENR = 0`: the fast-path check fails with `backlight ... None`.

Honest about what this is: a fix at the loader level for something whose root
cause is not yet identified. It
is the right place for it anyway -- it fixes every firmware at once, including
any future one with the same habit -- but it does not change tinyPFA's own
setting, and raising that in tinyPFA's CONFIG -> BRIGHTNESS menu and saving
would address the cause directly.

The fast-path test previously asserted the backlight stays *off*; it now
asserts it is started. The DFU escape hatch still asserts nothing is lit,
because that path returns before `backlight_init()`.

## The real cause: the loader's teardown, not the relink -- 21 December 2026

The tinyPFA dark-screen hunt ended somewhere other than where it started, via
one decisive observation from the user: **before the loader was installed,
tinyPFA started fine on battery.**

That reframed everything. Same firmware, same load, so brownout was out, and
the cause was something we introduced -- either the relink or the loader.

### Separating the two, with a 44-byte write

The app slot already held relinked tinyPFA, so replacing only the loader at
0x08000000 with the Stage 1 trampoline left the *same image in the same slot*
with the loader's handover removed. Nothing else changed.

Result: **relinked tinyPFA boots fine on battery from the trampoline.** The
relink is innocent; `jump_to_app()` was at fault.

This is the cheapest experiment in the whole bring-up and it should have come
much earlier. Two rounds were spent on backlight theories before it.

### The fix: stop needing a teardown

`jump_to_app()` carried about forty lines undoing the loader's own setup --
SPI reset, GPIO and AFR back to reset values, peripheral clocks cleared, the
clock tree wound from 72 MHz PLL back to HSI, flash latency restored, cycle
counter stopped. All of it existed because the loader configured everything
*before* deciding whether to hand over.

So the fast path now runs **before `clock_init()`**. It needs only flash reads
for the CRC and GPIOA for the levers, both available straight out of reset, so
the application is entered from a chip in its reset state -- which is exactly
what the trampoline does, and the trampoline is the only handover proven on
hardware for all three firmwares. `jump_to_app()` is now VTOR, MSP, branch.

The menu path no longer jumps at all: after writing the state page it calls
`NVIC_SystemReset()` and the fast path performs the handover on the way back
up. There is now **one** handover in the loader rather than two, so the rarely
exercised one cannot drift from the proven one.

Confirmed on hardware: tinyPFA boots on battery. *(Reopened 22 December 2026 -- it does not, reliably. See "The tinyPFA dark screen is not software" below.)*

### What was NOT established

Which register in the old teardown actually broke tinyPFA is still unknown.
The teardown was eliminated rather than bisected, because bisecting needed a
user-in-the-loop battery test per iteration and the structural fix was
available immediately. Candidates never ruled out individually: stopping and
restarting HSE (a crystal restarted from warm may settle differently from one
started cold, and the supply ramp differs on battery), clearing the GPIO and
peripheral clocks, and `__disable_irq()` -- though ChibiOS does clear PRIMASK
in `chcore_v7m.h`, so that last one is unlikely.

It is worth being clear that "fixed by construction" is not the same as
"understood". If a future firmware misbehaves through the loader, the reset-
state handover is no longer a suspect, but the reason the old one failed would
still have to be worked out.

### Two wrong turns on the way, recorded deliberately

1. **Backlight pre-lighting.** Lit the panel before the fast-path jump, on the
   theory that the LED boost converter needed a stiffer rail to start than to
   keep running. It changed nothing, for a reason that had nothing to do with
   the theory: `jump_to_app()` cleared `DAC1EN` and returned PA5 to a digital
   input, so the fix was never exercised. After fixing that, it *still* could
   not work -- ChibiOS's `hal_lld_init()` does `rccResetAPB1(0xFFFFFFFF)`,
   which resets DAC1 in every application before its `ui_init()` sets the
   brightness. The loader cannot hand a lit lamp to an application at all.
   Reverted on the fast path; kept for the menu path, where it is needed.

2. **Brightness.** Spent a round on the theory that tinyPFA asked for a
   brightness too low to start the converter. It reads 70%, identical to
   NanoVNA-D and DipStick. All three write DAC 3010.

Both were plausible, both fitted the evidence available at the time, and both
were wrong. The observation that settled it -- "it worked before the loader" --
was available much earlier and was not asked for.

### Costs of the restructure

| | before | after |
|---|---|---|
| fast-path CRC | at 72 MHz | at 8 MHz, ~150 ms slower |
| menu hold window | 20 ms | ~180 ms (delay_ms is calibrated for 72 MHz) |
| switching firmware | jumps directly | reboots first, ~1 s longer |
| handovers in the loader | 2 | 1 |
| loader size | 11,536 B | 11,472 B |

The wider hold window is an accidental improvement: 20 ms was tight enough
that the gesture had to be held before power-on to catch it at all.

## Adding a fourth firmware: NanoVNA-X -- 22 December 2026

NanoVNA-X (`github.com/momentics/NanoVNA-X`, 0.9.106, commit `2b2962e`) was
added to see what adding an *unfamiliar* fork actually costs, rather than one
of the three the tooling was written against. It is the first fork that is not
simply a NanoVNA-D tree with edits: it has been restructured into
`src/ include/ boards/ config/ third_party/`, and nothing the tooling looked
for was where it looked.

**Status: runs on hardware.** Flashed from the card on 22 December 2026 and it
booted, sweeps, and **its calibration survives a switch away and back**. The ZK
profile is confirmed *on the device*, not just in the image: CONFIG offers
**"ZeeTK" as the only band-mode option**, so the build that is running is the
one linked against the ZeeTK band strategy -- a wrong RF profile would
otherwise be invisible, since the boot selector cannot tell one working
firmware from another.

### The round trip is what vindicated the layout fix, and the boot was not

Booting proved nothing about the settings region. With the old, 28-KB-too-high
value the image would have booted *exactly* the same way: the guard
`APP_BASE + len > set_start` would still have passed, and `flash_image()`
erases `APP_BASE..FLASH_END` regardless of where the settings start. The error
only ever shows on the way back.

What it would have cost, had it stood -- restore beginning at `0x08023800`
instead of `0x0801C800`, leaving a 28,672-byte window erased:

| slot | range | outcome |
|---|---|---|
| 0 | `0x0801C800..0x08020800` | **lost entirely** |
| 1 | `0x08020800..0x08024800` | 12,288 of 16,384 B lost |
| 2--6 | `0x08024800..0x08038800` | intact |
| config | `0x08038800` | intact |

That is the worst shape such a bug can take. **Slot 0 is the default slot**, so
the common case breaks while slots 2--6 come back perfectly; and the config
block survives, so brightness, band mode and the rest return correctly and make
the save/restore look like it is basically working. The report would have been
"calibration sometimes doesn't survive", with no reason to suspect an address.

It is also the first time the loader has handled this range at all: 145,408
bytes starting at `0x0801C800`, lower and larger than any of the other three,
and the only one that reaches the sweep-state page at `0x0803F800`. Confirmed on
hardware, 22 December 2026.

### Four things had to change, and only one of them was cosmetic

**1. Finding the board files.** `relink.sh` had `NANOVNA_STM32_F303/` hardcoded
in two places. It now looks for the `STM32F303xC.ld` that has a `board.c` beside
it. ChibiOS vendors its own copy of that linker script, but its `ld/` directory
holds nothing else, so the `board.c` test tells the board's script from the
library's. Resolves to exactly one file in all four trees.

**2. The settings region was silently wrong -- the one that mattered.**
`fwinfo.py` computed the region from the *top* of flash, which is how the other
three pack it. NanoVNA-X pins it instead to its own
`FLASH_CALIBRATION_SECTOR_START` (`0x0801C800`), which is **28 KB below** where
the top-anchored sum puts it, and keeps a separate sweep-state page up at the
last page of flash. The old code returned `0x08023800`.

That number is used twice: as the ceiling for the image, and as the byte range
copied to the card and back. Too high in both directions is the bad way to be
wrong -- the loader would have handed 28 KB of live calibration to the image as
free space, *and* saved the wrong bytes across a switch. Nothing in the build,
the verifier or the emulator would have objected, because every one of them
asks `fwinfo.py` for the answer. It would have shown up as calibration quietly
not surviving, on one firmware, which is a long way to walk back.

The start is now the lowest address the firmware persists anything to --
including pages outside the calibration region, which is how the sweep-state
page gets covered -- and the length always runs to the top of flash. Running to
the top costs card space for a region the firmware does not use; stopping short
of a page it does use loses that page on every switch. The three known
firmwares come out byte-identical to before:

| firmware | settings start | length | app space |
|---|---|---|---|
| NanoVNA-D | `0x08023800` | 116,736 | 129,024 |
| DipStick | `0x0802D800` | 75,776 | 169,984 |
| tinyPFA | `0x08023800` | 116,736 | 129,024 |
| NanoVNA-X | `0x0801C800` | 145,408 | 100,352 |

A smaller bug hid under it: `val()` ran the macro text through `eval`, and
`0x0801C800U` is not valid Python, so it returned its default of `None`
*quietly* and fell back to the top-of-flash path. C integer suffixes are now
stripped, and macros used inside other macros are substituted.

**3. The `UDEFS` anchor is now conditional-depth aware.** Step 3 of the relink
appends `-DCORTEX_VTOR_INIT`, and it is the step that must not misfire: without
it ChibiOS zeroes `SCB->VTOR` and the board comes up with the backlight on,
nothing drawn and no USB. NanoVNA-X's last `UDEFS` line is

```make
ifeq ($(RF_PROFILE),ZK)
UDEFS += -D__ZEETK__
endif
```

so anchoring on "the last `UDEFS` line" would define `CORTEX_VTOR_INIT` only in
ZK builds. **This was not a live bug** -- the old regex required `UDEFS` with no
space before `+=` and so skipped that line, and DipStick's equivalent trap
(`UDEFS+= -DDT_DEBUG` inside `ifeq ($(DT_DEBUG),1)`) was skipped because of its
leading space. Both were dodged by punctuation, not by design. The anchor now
tracks `if*/endif` nesting and takes the last `UDEFS` line at depth 0, which is
the same line all four trees were already getting, and refuses outright if no
unconditional one exists rather than guess.

**4. Two build quirks, and a size problem.** The retry ladder is now a loop
rather than a single retry, because the fixes compose:

- `USE_LDOPT += --print-memory-usage` on an empty variable leaves a leading
  space, and ChibiOS `rules.mk` splices `USE_LDOPT` into a comma-joined `-Wl,`
  list -- which the space then splits in two, so GCC sees a bare
  `--print-memory-usage,--defsym=...`. Setting it on the command line drops the
  space, and make ignores the `+=` as well.
- It does not fit. NanoVNA-X builds at `-O2` for F303 and leaves 10.8 KB spare
  at `0x08000000`, so it overruns a 16 KB loader by 5,604 bytes. At `-Os` it
  fits. The ladder now recognises the overflow and retries at `-Os` once.

### The ZK profile

The user's board is **NanoVNA-h4_4.4_ZK**, and NanoVNA-X has an `RF_PROFILE`
switch that the other three forks have no equivalent of. `RF_PROFILE=ZK` pins
the synth to `SI5351_BAND_SJWCH5351` and reduces the band-mode menu to a single
"ZeeTK" entry; `STANDARD` offers Si5351/MS5351/SJWCH5351 at runtime. Confirmed
in the image: the ZK build contains `ZeeTK` and none of the other three
strings.

`add-firmware.sh` now takes `--make V=X`, repeatable, and threads it through
every build and clean in the ladder. Without it the script would quietly have
produced a STANDARD image -- which is a difference in RF behaviour that no part
of this project would catch, since the boot selector cannot tell one working
firmware from another.

The ZK image is 98,076 B, 384 B *smaller* than STANDARD, because the runtime
Si5351 and MS5351 band tables drop out.

Worth noting for this board: NanoVNA-D 1.2.52, tinyPFA and DipStick offer only
Si5351 and MS5351 and have **no ZeeTK entry at all**, so NanoVNA-X is the only
one of the four with a band strategy that matches the front end.

### An emulator gap, found by the new firmware

NanoVNA-X first traced to a spin at `__early_init+0x54` while the other three
reached `st_lld_init`. The instinct is to blame the relink; the standing rule
here is to suspect the model first, and the model was at fault.

The loop reads `RCC` offset `0x24` and waits on bit 1. That is **CSR/LSIRDY**,
not `BDCR` -- a `0x20`/`0x24` slip that cost a detour through ChibiOS's LSE
code, which turned out to be identical in both trees and disabled in both.
NanoVNA-X sets `STM32_LSI_ENABLED TRUE` in its auto-RTC branch where NanoVNA-D
sets it `FALSE`, so it is the only one of the four that waits for the LSI.
`h4sim` modelled `CR`'s ready bits but not `CSR`'s or `BDCR`'s. Both are now
modelled, with the read-only ready bits masked out of what a read-modify-write
stores, as `CR` already did.

NanoVNA-X then runs to `main+0xDC` -- further than any of the other three get.

### Results

| check | result |
|---|---|
| `fwinfo.py`, three known firmwares | **unchanged**, byte for byte |
| relink, all four trees | one correct `STM32F303xC.ld` each |
| `CORTEX_VTOR_INIT` anchor, all four | depth 0, same line as before |
| build (ZK, `-Os`) | 98,076 B, 2,276 B headroom |
| rebuild reproducibility | 4 bytes differ -- the build timestamp |
| `verify.py` | **PROBLEMS: none**; `Reset=0x080041A1`, 99.1% of flash |
| `diag.py check`, all four | VTOR `0x08004000`, app entered |
| `diag.py trace nanovna-x` | reaches `main+0xDC` |
| `diag.py card` (4 images) | **card looks good** |
| `test_boot.py` | **41 passed, 0 failed** |
| `__ZEETK__` present in image | yes; `Si5351`/`MS5351` absent |

### What this says about the cost of a fourth firmware

The relink itself was free -- same three edits, same reset vector
`0x080041A1`, no new mechanism. Everything that cost anything was the *tooling's
assumptions about tree shape and flash layout*, and the expensive one was
silent: a wrong settings address that every downstream check would have agreed
with. A fork that keeps NanoVNA-D's layout will still just work; one that does
not needs its layout read from its own macros, not inferred.

The headroom is the real caveat. 2,276 bytes, at an optimisation level upstream
does not use, on a project that is actively growing. The next NanoVNA-X release
may simply not fit under a 16 KB loader.

## The tinyPFA dark screen is not software -- 22 December 2026

The entry above says tinyPFA boots on battery. It does not, reliably. The user
reported it failing again, every power-on, by both boot routes. This section
records what that round of testing established, including that the earlier
"fixed" was a single passing trial of an intermittent fault.

### What the symptom actually is

Three observations, each of which removes a theory:

| observation | removes |
|---|---|
| the panel is **completely dark**, not lit-but-blank | VTOR and the handover: that signature is backlight-on, nothing-drawn |
| the loader's **own menu lights on battery** | the rail and the LED converter, at DAC 3010 |
| **NanoVNA-D still boots on battery** | a flat cell as a blanket explanation |

And the one from the first round still stands, and is still the strongest
single clue: **it stays lit after USB is unplugged again.** Nothing writes the
DAC on a USB unplug, so whatever this is, it is harder to *start* than to keep
*running*.

### The brightness hypothesis is dead

The natural reading was that tinyPFA asks for a DAC value below the
converter's start threshold where the other two do not. Tested directly:
brightness read 70%, was set to 100%, and the board then powered up correctly
on battery. But **the value had reverted to 70% by the time it was checked, and
it has since powered up correctly at 70% as well.** So the 100% was not the
fix; something else changed during that USB session, and the obvious candidate
is that plugging in to change the setting put charge into the cell.

### There is no code difference to find

Checked rather than assumed, tinyPFA against NanoVNA-D:

- `lcd_setBrightness()` -- identical, `dac_setvalue_ch2(700 + b*(4000-700)/100)`.
- Its call site -- identical, end of `ui_init()`, under `__LCD_BRIGHTNESS__`.
- `NANOVNA_STM32_F303/dac_v1.c` -- **byte-identical**.
- `dac_init()`'s position in `main()` -- identical, immediately before
  `load_settings()` in both.
- `backup_0` bitfield layout -- byte-identical (already established).
- si5351 output enables -- identical writes; NanoVNA-D actually uses *more*
  8 mA drive-strength entries than tinyPFA, so "tinyPFA draws more" is not
  supported by the source either.

So there is no difference anywhere in the backlight bring-up, and no evidence
from the code that tinyPFA presents a heavier load. An explanation resting on
either would have to invent its mechanism.

### Where this leaves it

Open, and currently **not reproducible** -- it has booted correctly on battery
several times in a row since. The honest description is a marginal, state-of-
charge-dependent behaviour around the converter's start threshold, which the
"stays lit after unplug" observation supports and nothing in the firmware
explains.

What makes the earlier evidence weaker than it looked:

- "Relinked tinyPFA boots on battery from the trampoline" and "tinyPFA boots on
  battery with the restructured loader" were each **one trial** of a fault now
  known to be intermittent. Neither cleared the loader; both were luck as
  easily as proof.
- `vbat` 4194 mV was measured on USB, so it is the charger's constant-voltage
  limit, not the cell's health. That caveat was recorded at the time and is now
  the live question.

**The one fix that is not available:** having the loader start the converter
before handing over. ChibiOS `hal_lld_init()` does `rccResetAPB1(0xFFFFFFFF)`,
which resets DAC1 and drops PA5 before the application's `ui_init()` ever runs,
so the loader cannot hand a lit panel to any firmware. That was established in
the first round and has not changed.

**Next, in order:** establish whether failure tracks state of charge -- run the
cell down and retest, then charge fully and retest -- before touching any more
code. If it tracks charge, this is a battery, not a boot selector. Only if it
fails from a full cell is there anything left for the trampoline swap to tell
us, and that experiment needs repeating several times rather than once.

### An unrelated bug found on the way

The loader's stack top was `ORIGIN(ram) + LENGTH(ram)` = `0x2000A000`, and
tinyPFA keeps its DFU breadcrumb at `0x20009FF0`, read in `__early_init` before
`.data`/`.bss` init because a system reset does not clear RAM. Sixteen bytes
below the top means the loader's **fourth pushed word lands exactly on it**.
The comment in `loader.ld` claimed the stack "never reaches down that far from
the top"; it reaches there immediately.

Nothing had broken, because a false trigger needs exactly `0xDEADBEEF`. But the
loader now resets into the application, so it runs with that word live, and the
failure mode is a silent jump into the ROM bootloader -- no display, no
application, which looks like exactly the symptom being chased. It is not the
cause here, but it was worth 16 bytes of stack to remove. `__stack_top__` is now
`0x20009FF0`, with linker asserts covering both ends.

## What each firmware actually keeps in its settings region -- 22 December 2026

Prompted by a fair question: *what cal does tinyPFA have?* The honest answer
turned out to be "almost none, and none you can reach", which matters because
it changes what the calibration claim can say.

| | cal types | `_cal_data` shape | reachable cal UI |
|---|---|---|---|
| NanoVNA-D | 5 (OPEN/SHORT/LOAD/ISOLN/THRU) | `[CAL_TYPE_COUNT][SWEEP_POINTS_MAX][2]` | yes |
| DipStick | as NanoVNA-D | per sweep point | yes |
| NanoVNA-X | as NanoVNA-D | per sweep point | yes |
| **tinyPFA** | **1 (`CAL_LOAD`)** | **`[1][2][2]` -- four floats** | **no** |

tinyPFA kept the struct field and dropped the sweep dimension: `CAL_TYPE_COUNT`
is `1` and `_cal_data` is 16 bytes. More to the point, upstream comments out the
whole route to it -- `CALIBRATE`, `RECALL`, `SAVE SETTINGS` and `MARKER` and
`STIMULUS` are commented out of `menu_top`, and the `cal` shell command is
commented out of the command table. `menu_cal` is still compiled; its only
reference in `ui.c` is the dead line in `menu_top`.

So there is no way to perform a calibration on tinyPFA from the device, and
"calibration survived a switch" cannot be demonstrated on it. That is a
property of the firmware, not a loader failure, and the status claims now say
so rather than quietly listing three of four.

**What the loader is still preserving for tinyPFA, and it is not nothing.**
`save N` and `recall N` remain live over the USB shell, and `load_settings()`
calls `caldata_recall()` at boot -- slot 0, or the slot id held in the RTC
backup. So all 7 slots are real, written and read; they hold `properties_t`,
which for tinyPFA is the measurement setup: frequencies, sweep points, trace
and marker configuration, `tau`, `decimation`, `log_type`, `fft_mode`. Losing
that region would lose every stored setup. There is a `TINYPFA.SET` of 116,736
bytes on the test card, so the round trip demonstrably happens.

Worth noting for anyone reading the sizes: tinyPFA's region is 116,736 bytes
of which 114,688 is seven 16 KB slots, and `properties_t` is far smaller than a
slot. Most of that region is erased space, which is exactly why
`restore_settings()` skips chunks that are entirely `0xFF` -- it is the
difference between about five seconds and well under one.

## The loader destroys the factory calibration, and DipStick is the reason we noticed -- 22 December 2026

Found while working out why DipStick DT-2.0 splits its H4 build in two.

### What DipStick does, and why

As of `1cc65c8`, DipStick's H4 build is two parts around a deliberate hole:

```
0x08000000  part A, 142 KB   start-up, code, most constant data
0x08023800  18 KB            never written -- the stock firmware's cal slot 0
0x08028000  part B, 22 KB    DipStick's three largest fonts
0x0802D800                   DipStick's own storage, unchanged
```

Their reasoning, from the commit message: DT-1.17 had **20 bytes** left below
`0x08023800`, and that address is where the *stock* firmware keeps its factory
calibration. DipStick never writes there so that a user who installs it and
later returns to stock still has that calibration. Rather than break the
promise, they jumped the slot.

Two details that matter to anyone integrating it: a raw `.bin` of both parts
would carry zeros across the stock slot and erase it, so **the `.bin` is part A
alone** and the real artefact is a DfuSe `.dfu`. And part B carries a build
mark at each end which part A checks (`dt_partb_check`) before drawing
anything -- a mismatch gets a message in the stock font and update mode. It
fails loudly, which is the right call.

### What that implies about this loader

`flash_image()` does `flash_erase_range(APP_BASE_ADDR, FLASH_END_ADDR -
APP_BASE_ADDR)` -- `0x08004000` to `0x08040000`, the lot -- and
`restore_settings()` then writes back only the chosen firmware's own region.

On the **first** selection, `have_state` is false, so `save_settings()` is
never called, and there is no `.SET` on the card for `restore_settings()` to
read. So the sequence is: erase everything, restore nothing.
**`0x08023800` is erased and not replaced.** The factory calibration is gone,
and it is gone before the card holds a copy of anything.

Every switch after that round-trips correctly. It is specifically the first
one that is lossy, which is the worst time for it, because that is when the
user still has something irreplaceable and no reason to suspect otherwise.

This was never written down. Stage 0 said "back up the stock flash" without
saying that the backup is the *only* copy of the factory calibration from the
first menu selection onwards. It is now stated in `README.md` under both
Stage 0 and "How it works", and in `CHANGELOG.md` under known limitations.

**Not fixed, and the fix is not obvious.** The loader could copy the existing
settings region to the card before the first erase, but it does not know which
firmware is installed and therefore does not know the region's bounds -- that
is exactly the number `fwinfo.py` derives from source, and the loader has only
a flash image. A conservative "save everything above `0x08004000` on a first
run" would work and cost one 240 KB card write, once. Worth considering.

### And it reframes the DipStick update

The split exists to protect a slot that this loader erases anyway, so under the
boot selector it buys nothing. Two routes, neither free:

1. **Relink part A end-anchored** -- origin to `0x08004000`, region shortened
   by 16 KB so it still ends at `0x08023800`, part B untouched where it is.
   Part A's content is 126,200 bytes against a 129,024-byte region: **2,824
   bytes spare**. The loader would need to write two regions and skip the
   hole, which is a real new feature.
2. **Ask for a single-part H4 build** for the case where something else owns
   low flash. Asked on HamRadioDude/NanoVNA-DipStick#368.

Note also that `add-firmware.sh` takes `build/*.bin`, which under DT-2.0 is
part A alone. It would build, flash, fail `dt_partb_check` and drop to update
mode -- safe, but broken, and worth a guard before anyone tries it.

## Two firmwares shared one settings backup -- 23 December 2026

Found while putting a single-part DipStick DT-2.01 image on the card, by
reading the card's own directory before copying anything:

```
DIPSTICK.SET      75,776 bytes   = 0x12800, DipStick's settings length
TINYPFA.SET      116,736 bytes   = 0x1C800, tinyPFA's
NANOVNA-.SET     145,408 bytes   = 0x23800, NanoVNA-X's
```

Three `.SET` files for four firmwares, and the third named after neither
firmware. `path_for()` built the backup's name from the **menu name**, cut to
8 characters:

```c
for (; name[i] && i < 8; i++) { ... }      /* "NanoVNA-D" -> "NanoVNA-" */
```

`NanoVNA-D` and `NanoVNA-X` both cut to `NanoVNA-`, so they shared one file.
`restore_settings()` reads `e->set_len` bytes from it with no check of what it
holds, so selecting NanoVNA-D would have programmed the first 116,736 bytes of
**NanoVNA-X's** settings region into NanoVNA-D's region at `0x08023800`: not a
missing calibration, a calibration made of another firmware's bytes. The file
length says NanoVNA-X wrote it last, so NanoVNA-D's saved calibration was
already gone before this was noticed.

This was introduced on 22 December by adding NanoVNA-X as a fourth firmware.
The two earlier "calibration survived a switch" results on NanoVNA-D were
real; there were only three firmwares then, and no two of their names collided.
A latent trap in a function written for three entries, sprung by the fourth.

`CARD-LAYOUT.md` had the rule written down -- "Its first 8 characters,
sanitised, also name the `.SET` backup file, so keep the first 8 distinct" --
and the entry added for NanoVNA-X broke it. Writing a constraint in the
documentation does not enforce it. It is now in a test.

### The fix

Name the backup from the **image file** in `INDEX.TXT` instead:
`NANOVNAD.BIN` saves to `NANOVNAD.SET`. That name is already 8.3, so nothing
is truncated, and it is distinct per entry because it names a distinct file on
the card. Two entries collide only if they name the same image, in which case
they are the same firmware and one backup is correct.

`state_t` gained `file[13]`, so `STATE_VERSION` went to 2 and a page written
by an older loader is not valid: the menu appears once more and one more
firmware write happens. Nothing stored is at risk. The loader grew from 11,528
to 11,572 bytes of 14,336.

### Verified

- `t_set_name_collision` in `test_boot.py`: installs `NanoVNA-D`, switches to
  `NanoVNA-X`, and checks the card holds `NANOVNAD.SET` and no
  `NANOVNA-.SET`. **48 passed, 0 failed.**
- The same test against the old naming, with only the two call sites reverted:
  **46 passed, 2 failed**, failing exactly on those two checks. A test that
  has not been seen to fail proves nothing, and this one has.
- `diag.py check`: all four firmwares still keep VTOR at `0x08004000`.
- `diag.py card /k/FIRMWARE`: card looks good, all four enter the slot.

### On the card

`NANOVNA-.SET` was renamed to `NANOVNAX.SET`, which its length identifies it
as. NanoVNA-X keeps its saved settings. NanoVNA-D's are not recoverable -- it
will erase its region on the next selection and start from the firmware's own
defaults.

## A single-part DipStick DT-2.01 runs under the loader -- 23 December 2026

DT-2.0 put the H4 firmware in two parts around the stock calibration slot at
`0x08023800`, which it never writes so a user can return to stock with the
factory calibration intact. Under this loader that slot is erased on every
firmware write anyway, so the 18 KB hole protects nothing and the two parts
only make the image harder to handle.

The fallback this project had planned -- relink part A end-anchored, origin
`0x08004000`, region shortened by 16 KB so it still ends at `0x08023800` --
**does not fit, and the figure that said it would was out of date.** It came
from DT-1.09, where part A was 126,200 bytes against a 129,024-byte region.
On current upstream:

```
part A        139,536 bytes   5,872 free below the stock slot
part B         22,196 bytes     332 free below DipStick's slots
end-anchored region           129,024 bytes  ->  overruns by 10,512
```

So the only route is a single-part build, which is what was asked for on
HamRadioDude/NanoVNA-DipStick#368 and is now written as a patch:
`DT_SINGLE_PART=1` selects a second linker script whose `flash0` runs from
`0x08000000` to DipStick's own slots, with part B's fonts in `.rodata` and no
DfuSe file. Everything the two scripts must share is marked `DT-LD-SHARED` in
both and compared by a check that fails the build if they drift, because two
nearly-identical linker scripts is exactly the arrangement that rots.

### Built and relinked

```
upstream two-part, pristine and patched   byte for byte identical (all four artefacts)
single-part, unrelinked                   161,288 bytes, ends 0x08027608
single-part, relinked to 0x08004000       161,304 bytes, reset 0x080041A1
headroom before its settings region         8,680 bytes
```

The two-part build being byte-identical with the option off was checked
against a pristine clone, not against the patched tree -- the first comparison
proved only that the build was reproducible, which is not the same claim.

### Confirmed on hardware

NanoVNA-h4_4.4_ZK. The loader wrote 161,304 bytes, reset, and DipStick
started. **The calibration survived**: `DIPSTICK.SET` keeps its name through
the `.SET` naming fix, because that name was already derived from the image
file. No "firmware is incomplete" screen, which is what a part-B check still
compiled in would have produced.

### Not checked

The simulator was not run: there is no host C compiler on this machine, only
the ARM one. The patch touches no `.c` or `.h` file and the simulator does not
use a linker script, so it should be unaffected, but that is an argument, not
a test. Upstream CI will settle it.


## The single-part option is merged upstream -- 25 December 2026

HamRadioDude/NanoVNA-DipStick#387 is **merged**, as commit `10ee7c8` on
upstream `main`, and #368 is closed. `DT_SINGLE_PART=1` is now a plain
upstream build option rather than a patch this project carries.

The maintainer rebuilt every model on top of it and reports what the patch
claimed: with the option off every released file is byte for byte the same,
and with it on the H4 builds as one image ending below DipStick's own slots.
The CI run on the merge commit **passed**, which settles the one thing this
project could not check -- the simulator, for want of a host C compiler.

The hold before the merge was a reading of the house rule, not the work: the
rule said no new build options for optional features, and the maintainer had
taken that to mean anything in the code must be built, tested and supported by
the project. It was rewritten the same day to say that optional build options
may live in the code, off by default, byte-identical releases when off, and
that *the project does not build, release or support them*.

### What that leaves on this side

The option is unsupported upstream by that rule, explicitly: "whoever adds an
option keeps it compiling as the code changes, and an option that stops
building may be removed." So a DipStick release that breaks the single-part
layout is this project's problem to find, and the place to find it is a build
against upstream `main`, not a release of this loader. Two things in upstream
CI do the watching if they keep running: `tools/check_f303_ld.py`, which fails
the build when the two H4 linker scripts drift, and the `DT_SINGLE_PART=1`
build step itself.
