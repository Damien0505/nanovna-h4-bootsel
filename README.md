# NanoVNA-H4 SD-card boot selector

Run several firmwares on one NanoVNA-H4 and pick one at power-on from the
microSD card, instead of reflashing from a PC each time. Targets
[NanoVNA-D](https://github.com/DiSlord/NanoVNA-D) (DiSlord),
[tinyPFA](https://github.com/erikkaashoek/NanoVNA-D/tree/DMTD) (Erik Kaashoek,
the `DMTD` branch),
[DipStick](https://github.com/HamRadioDude/NanoVNA-DipStick) (HamRadioDude) and
[NanoVNA-X](https://github.com/momentics/NanoVNA-X) (momentics).

**Version: `v0.1.0-alpha`** — see [CHANGELOG.md](CHANGELOG.md) for what works
and what is known broken, and [CONTRIBUTING.md](CONTRIBUTING.md) before opening
a pull request. The loader draws its version in the top right of every screen;
please quote it in bug reports.

> **Tested on exactly one board.** Everything below was confirmed on a single
> NanoVNA-h4_4.4_ZK. The H4 ships in several revisions (4.2, 4.3, 4.4) with
> different synths and RF front ends, and none of the others has been tried.
> If you run it, [please say how it went][testing] — board revision included.
> That is the single most useful thing anyone can contribute right now.

[testing]: https://github.com/Damien0505/nanovna-h4-bootsel/issues/1

**Status: working on hardware.** Confirmed on a NanoVNA-h4_4.4_ZK, 21--22
December 2026: **all four firmwares boot and sweep from the SD card**, and the
menu and the fast path both work. **Calibration survives a switch away and
back** on NanoVNA-D, DipStick and NanoVNA-X, which is the claim the whole
design rests on. tinyPFA is excluded for a reason of its own rather than a
failure: it has no reachable calibration UI, so there is none to round-trip
(see below). Every bug found on the way, including the ones whose fixes were
wrong first, is written up in [bootsel/RESULTS.md](bootsel/RESULTS.md).

**One open fault:** tinyPFA sometimes comes up with a dark panel on battery.
It is intermittent, there is **no code difference** between tinyPFA's and
NanoVNA-D's backlight paths, and the loader's own menu lights on battery -- so
it is most likely a state-of-charge effect at the LED converter's start
threshold rather than anything the boot selector does. It is not fixed and it
is not understood; see
[the tinyPFA dark screen](bootsel/RESULTS.md#the-tinypfa-dark-screen-is-not-software----22-december-2026).

[NanoVNA-X](https://github.com/momentics/NanoVNA-X) was added last (22 December
2026) and is the one that stress-tested the tooling: the first fork that is not
a NanoVNA-D tree with edits, with a restructured layout and its own flash map.
Adding it found a bug that would have handed 28 KB of live calibration to the
firmware image as free space -- see
[Adding a fourth firmware](bootsel/RESULTS.md#adding-a-fourth-firmware-nanovna-x----22-december-2026).
It is built here for this board's ZeeTK front end, confirmed on the device
where "ZeeTK" is the only band-mode option offered, and it fits in 98,076 of
100,352 bytes -- only at `-Os`.

## How it works, and what it cannot do

The SD card is on SPI and is not memory-mapped, so the Cortex-M4 cannot execute
from it. **No firmware can ever run off the card.** This is therefore a
stage-and-reflash loader, not execute-in-place multiboot:

```
0x08000000  boot selector            16 KB   (14 KB code + a 2 KB state page)
0x08004000  application slot                 one firmware at a time
   ...      each firmware's settings         saved to the card on a switch
0x08040000
```

A normal power-on costs nothing: the loader CRC-checks the slot against its
state page and jumps, without reading the card or lighting the panel. That
check and the jump happen **before the loader configures anything** -- before
the PLL, before SPI -- so the firmware is entered from a chip in its reset
state, which is what it expects and what `__early_init` is written for.
Choosing a firmware from the menu writes the state page and then resets the
board, so that handover goes the same way: there is one path into a firmware,
not two. Changing
firmware takes about 5-7 seconds and carries that firmware's calibration data
to and from the card, so each one keeps its own calibrations.

> ### Installing this destroys your factory calibration
>
> Writing a firmware erases **everything** above the loader,
> `0x08004000` to `0x08040000`, and then restores only the chosen firmware's
> own settings region from the card. On the **first** selection there is no
> saved state and no `.SET` file yet, so nothing is copied to the card
> beforehand: the stock firmware's calibration slot 0 at `0x08023800` — the
> factory calibration your H4 shipped with — is erased and not replaced.
>
> Every switch after that round-trips correctly through the card. It is the
> first one, before the card has a copy of anything, that is lossy.
>
> **The Stage 0 full-flash backup is therefore the only copy of your factory
> calibration.** Take it, and keep it somewhere you will still have it in a
> year. This is also why DipStick's H4 build goes to the trouble of splitting
> itself in two around `0x08023800` — it protects that slot deliberately, and
> the boot selector defeats that protection.

### The three power-on gestures

| held at power-on | what happens |
|---|---|
| nothing | fast path: CRC-check the slot and jump straight into the firmware |
| jog **left or right** | the menu (hold it as you switch on; the window is ~180 ms) |
| jog **centre** pressed in | hand over to the STM32 ROM bootloader (DFU) |

The centre press is deliberately *not* a way into the menu. It is the loader's
own escape hatch, and it is checked before `clock_init()` runs -- before the
PLL, before USB, before the card. That early check is the whole reason it is
dependable: the ROM expects to start from a chip that has just come out of
reset, which is precisely what it gets. The applications' own `reset dfu` has
to dismantle a configured 72 MHz system with a live USB peripheral instead,
which is why it is unreliable on this part (it worked from NanoVNA-D and hung
in the ROM from DipStick). The applications also check a button at boot, but
only the loader's check still works when the slot is empty, half-written or
corrupt -- which is when you actually need it.

Inside the menu the centre press selects. That is unambiguous because it is a
different moment, but it does mean the menu must be edge-triggered rather than
level-triggered: see the note in `menu()`.

## Adding a firmware

```bash
export PATH="$PWD/toolchain/bin:$PATH"
bash bootsel/tools/add-firmware.sh https://github.com/DiSlord/NanoVNA-D.git \
     --name NanoVNA-D --card /d
```

Clone or copy, relink to `0x08004000`, build, compute the settings region,
verify the result and write it to the card with its `INDEX.TXT` line. Only
works on F303 forks of NanoVNA-D, and only from source -- absolute addresses
are fixed at link time, so a prebuilt `.bin` cannot be moved.
See [bootsel/CARD-LAYOUT.md](bootsel/CARD-LAYOUT.md).

## What it looks like

Not mockups -- these are the emulated ST7796S framebuffer, rendered from the
real `bootsel.bin` running in `bootsel/sim`. Regenerate with
`cd bootsel/sim && python shots.py`.

Hold the jog **left or right** at power-on and you get the menu. Versions come from the
fifth field of `INDEX.TXT`; the yellow bar marks what is already in the slot,
and picking that one boots straight away with no reflash:

![Boot menu](bootsel/sim/screen-menu-installed-other.png)

Jog to move the highlight; press to boot:

![Boot menu, third entry selected](bootsel/sim/screen-menu-dipstick.png)

Switching firmware erases the app region, writes the chosen image from the
card and restores that firmware's calibration. About 5-7 seconds:

![Writing firmware](bootsel/sim/screen-writing.png)

Anything that goes wrong stops here rather than half-booting, and says where
the escape hatch is:

![Error screen](bootsel/sim/screen-error.png)

A normal power-on shows none of this: the loader CRC-checks the slot against
its state page and jumps without lighting the panel at all.

## Documentation

| Document | What |
|---|---|
| [bootsel/DESIGN.md](bootsel/DESIGN.md) | the design, with the verified flash maps |
| [bootsel/RESULTS.md](bootsel/RESULTS.md) | the relink experiment and what it proved |
| [bootsel/CARD-LAYOUT.md](bootsel/CARD-LAYOUT.md) | what goes on the SD card, and `INDEX.TXT` |
| [bootsel/loader/README.md](bootsel/loader/README.md) | the loader: footprint, files, design notes |
| [bootsel/sim/README.md](bootsel/sim/README.md) | the emulator: what is and is not modelled |
| [CONTRIBUTING.md](CONTRIBUTING.md) | how to build, test and contribute, and the rules that matter |
| [CHANGELOG.md](CHANGELOG.md) | what changed per release, and what is known broken |

## What is in here

```
bootsel/loader/     the boot selector itself: bare metal, no ChibiOS, 10,788 B
bootsel/trampoline/ 44 bytes, for the first hardware test only
bootsel/sim/        a partial STM32F303 emulator that runs the real binary
bootsel/tools/      add-firmware.sh, relink.sh, fwinfo.py, verify.py
```

The upstream firmware sources, the relinked working copies and the Arm
toolchain are **not** committed -- they are large and not mine. `bootsel/`
is the work.

## Reproducing from scratch

```bash
# 1. toolchain (Arm GNU 14.2.Rel1, extracted to ./toolchain)
curl -L -o /tmp/arm.zip \
  https://developer.arm.com/-/media/Files/downloads/gnu/14.2.rel1/binrel/arm-gnu-toolchain-14.2.rel1-mingw-w64-i686-arm-none-eabi.zip
mkdir -p toolchain && (cd toolchain && unzip -q /tmp/arm.zip)
export PATH="$PWD/toolchain/bin:$PATH"

# 2. upstream sources
git clone --depth 1 https://github.com/DiSlord/NanoVNA-D.git            ref-nanovna-d
git clone --depth 1 https://github.com/HamRadioDude/NanoVNA-DipStick.git ref-dipstick
git clone --depth 1 -b DMTD https://github.com/erikkaashoek/NanoVNA-D.git ref-tinypfa
git clone --depth 1 https://github.com/momentics/NanoVNA-X.git           ref-nanovna-x

# 3. relink each firmware to 0x08004000 and build
for n in nanovna-d dipstick tinypfa nanovna-x; do
  rm -rf work-$n && cp -r ref-$n work-$n && rm -rf work-$n/build
  bash bootsel/tools/relink.sh work-$n 0x08004000
done
(cd work-nanovna-d && make TARGET=F303 -j4)
(cd work-dipstick  && make TARGET=F303 -j4)
(cd work-tinypfa   && make TARGET=F303 -j4 \
   USE_OPT="-Og -fno-inline-small-functions -ggdb -fomit-frame-pointer \
-falign-functions=16 --specs=nano.specs -fstack-usage -std=c11 -ffast-math \
-fsingle-precision-constant -Wno-incompatible-pointer-types")
# NanoVNA-X: RF_PROFILE=ZK for a ZeeTK board, USE_LDOPT to drop the leading
# space upstream leaves in it, and -Os because it does not fit at -O2.
(cd work-nanovna-x && make TARGET=F303 -j4 RF_PROFILE=ZK \
   USE_LDOPT=--print-memory-usage \
   USE_OPT="-Os -fno-inline-small-functions -ggdb -fomit-frame-pointer \
-falign-functions=16 --specs=nano.specs -fstack-usage -std=c11 -ffast-math \
-fsingle-precision-constant")
python bootsel/tools/verify.py

# ...or just let the tool work all that out for you:
#   bash bootsel/tools/add-firmware.sh https://github.com/momentics/NanoVNA-X \
#        --name NanoVNA-X --make RF_PROFILE=ZK --card /k

# 4. the loader
(cd bootsel/loader && make)

# 5. the emulator
pip install unicorn
(cd bootsel/sim && python -u test_boot.py)
```

`rm -rf work-$n/build` matters: `cp -r` gives every file the same mtime, so make
reports success without rebuilding and you silently verify the old binary.

## First steps on real hardware

**Status, 21 December 2026: all four stages done and passed on a real device.**
Several of them failed first time; the causes and the fixes are in
[bootsel/RESULTS.md](bootsel/RESULTS.md), including two fixes that were
themselves wrong. The three that would cost someone else the most time:
`CORTEX_VTOR_INIT` (now in `relink.sh`), the jog switch closing to VCC rather
than ground, and the loader needing to hand over from reset state rather than
configuring the chip and then winding it back.

If a firmware misbehaves under the loader, **the first test is to flash
`bootsel/trampoline/trampoline.bin` over `0x08000000` and leave the slot
alone**: 44 bytes, and it separates "the relink is wrong" from "the loader's
handover is wrong" in a single write. That one test is what eventually found
the last bug, after two rounds of theorising that did not.

Work up in stages so that when something breaks you know which part broke, and
verify the escape hatch **before** you need it.

### The escape hatch

Starting the STM32 ROM DFU bootloader, which lives in system memory and cannot
be erased, is the recovery path for every stage below, including a completely
blank or garbage flash. You also need `dfu-util` (or STM32CubeProgrammer); the
DFU device is `0483:df11`. Two routes work on HW v4.3:

- **Hold the jog button down at power-on.** No disassembly, and this is the one
  to use. It was the workhorse for the whole bring-up session.
- **Bridge `P1` at power-on.** `P1` is a 2-pin header; per
  `Schematic_NanoVNA-H4_REV4_3.pdf`, `Boot0` is pin 44 of U4 behind a
  `1N4148WS` (D2) and a 200 Ω series resistor (R9), so bridging it is current
  limited by design. The screen may stay blank -- the ROM does not drive the
  LCD. ⚠️ `BAT1` is **also** a 2-pin connector; that one is the battery.

**Do not rely on `reset dfu` from the running firmware.** It worked repeatedly
on NanoVNA-D and was how this session iterated without touching the board, but
the identical code path in DipStick jumped into the ROM and the ROM never
enumerated, leaving a stale COM port until a power cycle. `boardDFUEnter()`
only sets MSP and branches; it leaves USB configured and the clock at 72 MHz,
which the ROM's USB init does not expect. Convenient, not dependable.

### Stage 0 -- back up the stock flash, and check the part

```bash
dfu-util -a 0 -s 0x08000000:262144 -U stock-h4-backup.bin
```

**Do not skip this, and do not lose the file.** It is a byte-for-byte return
to how the device shipped, factory calibration included — and it is the *only*
copy you will have, because the first firmware you select from the menu erases
the stock calibration slot at `0x08023800` before the card holds a copy of
anything. See the warning under
[How it works](#how-it-works-and-what-it-cannot-do).

While you are in DFU, **check the NVM size reported in the target
information**. The STM32F303CC comes in 128 KB and 256 KB variants off the same
silicon, and ST only guarantees the first 128 KB on the cheaper one. Every H4
build, stock included, uses the full 256 KB, so a 128 KB part would be a
surprise -- but confirm it rather than assume, because the whole flash map here
depends on it.

**Done.** The DFU target reported `@Internal Flash /0x08000000/128*0002Kg` --
128 pages of 2 KB, so 262,144 bytes. It is the 256 KB part and the map holds.
The backup is `backups/stock-h4-tinypfa-20261221.bin` (SHA-256
`b08008b4...0d36a95c`).

Two surprises worth knowing if you are repeating this. The board shipped
running **tinyPFA**, not NanoVNA-D (factory build `v1.2.00-222-g99dcc92`,
1 January 2024). And its settings region is entirely `0xFF`: the unit arrived
with no saved configuration or calibration, so there was nothing to preserve.

### Stage 1 -- does a relinked firmware run at all?

This is the cheapest test and it isolates the one assumption everything rests
on, with none of the loader involved.

A relinked firmware **cannot** be flashed on its own: with `0x08000000` erased,
the core fetches `0xFFFFFFFF` as its reset vector and faults before any of your
code runs. So pair it with `bootsel/trampoline/`, 44 bytes that set `VTOR`,
load the application's stack pointer and branch -- nothing you have to trust.

```bash
(cd bootsel/trampoline && make)
dfu-util -a 0 -s 0x08000000 -D bootsel/trampoline/trampoline.bin
dfu-util -a 0 -s 0x08004000:leave -D work-nanovna-d/build/H4.bin
```

**Expected:** NanoVNA-D comes up and behaves exactly as normal. Touch, sweep
and the menus should all work.

If it does, the relink is sound and the loader is the only thing still in
question. If it does not, stop -- no amount of loader work will help, and the
problem is in the relink or in `jump_to_app`'s assumptions about handing over a
reset-like machine.

Do not leave the trampoline installed: it cannot select anything and cannot
recover.

**Done -- but it failed the first time, and the reason is worth your attention.**
A relinked firmware built without `-DCORTEX_VTOR_INIT=<base>` gives a dead
board: backlight on, nothing drawn, nothing on USB. ChibiOS's `port_init()`
assigns `SCB->VTOR = CORTEX_VTOR_INIT` during `chSysInit()`, which defaults to
zero and silently undoes every earlier attempt to point the vector table at the
relocated image. It is invisible at 0x08000000 because address 0 aliases to
main flash. `relink.sh` now sets it; if you relink by hand, do not omit it.
Full account in [bootsel/RESULTS.md](bootsel/RESULTS.md).

With the fix, all of this was confirmed on hardware:

| firmware | relinked | result |
|---|---|---|
| NanoVNA-D 1.2.52 | 90,208 B | boots, sweeps, survives reset via the trampoline |
| DipStick DT-1.09 | 144,344 B | boots, sweeps, survives reset via the trampoline |
| tinyPFA | 96,616 B | boots and sweeps, on USB and on battery |

DipStick has since moved to DT-2.01, whose H4 image upstream is in two parts
around the stock calibration slot. It runs here as a **single-part build**
(161,304 B, relinked), confirmed on hardware on 23 December 2026 with its
calibration intact. The build option for it, `DT_SINGLE_PART=1`, is **merged
upstream** (DipStick `10ee7c8`, 23 December 2026) and off by default, so no
patch is needed here any more -- but DipStick does not build, release or
support that option, so keeping it compiling is this project's job. See
`bootsel/RESULTS.md` for why the two-part image cannot simply be relinked.

"Sweeps" means real data, not just enumeration: NanoVNA-D returned 401 of 401
non-zero S11 points with |S11| 0.54-0.74 and smoothly rotating phase, which is
an unterminated port on an uncalibrated instrument and exercises the si5351,
mixer, codec and DSP.

### Stage 2 -- the loader, with one firmware

Set up the card as in [bootsel/CARD-LAYOUT.md](bootsel/CARD-LAYOUT.md) with
`INDEX.TXT` and one `.BIN`, then:

```bash
(cd bootsel/loader && make)
dfu-util -a 0 -s 0x08000000 -D bootsel/loader/build/bootsel.bin
dfu-util -a 0 -s 0x08004000:leave -D work-nanovna-d/build/H4.bin
```

Writing the application yourself the first time means the loader's fast path is
what gets tested, before its flashing path. Check in this order:

1. **Power on with nothing held.** It should boot straight into NanoVNA-D with
   no visible delay and without lighting a menu. (The state page is blank at
   this point, so in fact it will fall through to the menu -- see it, press to
   boot, then power-cycle again and *that* is the fast path.)
2. **Hold the jog switch at power-on.** The menu should appear and list the one
   entry, marked `*` once installed.
3. **Pull the card and power on.** It should still boot the installed firmware
   without touching the card at all.

### Stage 3 -- the rest of them, and switching

Add the other images with their own `INDEX.TXT` lines -- `add-firmware.sh
--card` writes them for you -- and exercise the part that actually matters:

- Switch firmware and time it. Expect roughly 5-7 seconds.
- **Calibrate one, switch to another, switch back.** The calibration must
  survive. This is the feature most likely to be subtly wrong, because every
  firmware disagrees about where settings live -- not only about the address
  but about how it is derived, since NanoVNA-X anchors its region to its own
  calibration sector while the others pack theirs against the top of flash --
  and the loader is moving those regions to and from the card.
- Check each firmware's **synth and RF-variant settings against the label on
  the back of your board**. Nothing in this project can detect a wrong variant;
  the boot selector cannot tell one working firmware from another. NanoVNA-X is
  the only one of the four with a ZeeTK band strategy, and it has to be built
  with `--make RF_PROFILE=ZK` to get it.
- Power-cycle a few times on each to confirm the fast path stays fast and the
  state page survives.

### Things most likely to bite, in order

1. **SD card compatibility.** The emulated card is an idealised SDHC. Real
   cards vary in SPI mode; the stock firmware wants a slow card and up to
   32 GB. If the loader cannot see the card, try a different one before
   suspecting the code. *Partly answered:* the stock firmware mounted the test
   card and listed its directory (`sd_list *` -> `SYSTEM~1`), and since the
   loader's SD code is ported from that same firmware, this is now much less
   worrying than it was.
2. **Shared SPI bus.** The LCD and the card are on the same bus. The loader
   drives chip select itself and drains the FIFO between devices, but this is
   the area with the least emulated fidelity.
3. **Power loss mid-write.** Should leave an invalid slot that the CRC catches,
   dropping you back to the menu. Worth deliberately testing once, with the
   backup from Stage 0 to hand.
4. **A firmware that does not survive the handover.** `jump_to_app()` winds the
   clock tree back to HSI with the PLL off because ChibiOS's `stm32_clock_init`
   expects a reset-like machine. If one firmware boots and another hangs,
   that handover is the first place to look.

## Licence

**GPL-3.0-or-later.** The loader ports code from NanoVNA-D, which is GPLv3, so
this is a derivative work and carries the same licence:

- `bootsel/loader/sd.c` is a port of the SD section of NanoVNA-D's `lcd.c`
- `bootsel/loader/flashprog.c` derives from `NANOVNA_STM32_F303/flash.c`
- `bootsel/loader/lcd.c` uses NanoVNA-D's ST7796S init sequence verbatim
- `bootsel/loader/board.h` takes its pin names from
  `NANOVNA_STM32_F303/board.h`

Each of those four carries the upstream copyright in its own header, and every
other file in `bootsel/` that is this project's own work carries the GPLv3
notice. The rest is written for this repository: the loader's `main.c`,
`hal.c`, `startup.c`, the flash-state and menu logic, the emulator in
`bootsel/sim/`, and the tooling in `bootsel/tools/`. The 5x7 console font in
`font6x8.c` is the conventional public-domain ASCII bitmap and is **not** taken
from NanoVNA-D, whose own `Font5x7.c` uses different glyph data.

`bootsel/loader/fatfs/` is [FatFs](http://elm-chan.org/fsw/ff/) R0.14b,
Copyright (C) 2021 ChaN, under its own permissive licence, which is retained in
the files. Only `ffconf.h` and the config include in `ff.h` are changed.

## Credit

The hard parts of this hardware were worked out by other people. This
repository only adds a loader in front of them.

| | Author | Repository |
|---|---|---|
| **NanoVNA-D** | DiSlord, after TAKAHASHI Tomohiro (TTRFTECH) | <https://github.com/DiSlord/NanoVNA-D> |
| **tinyPFA** | Erik Kaashoek | <https://github.com/erikkaashoek/NanoVNA-D/tree/DMTD> |
| **NanoVNA-DipStick** | HamRadioDude | <https://github.com/HamRadioDude/NanoVNA-DipStick> |
| **NanoVNA-X** | momentics | <https://github.com/momentics/NanoVNA-X> |
| **NanoVNA-H4 hardware** | hugen79 | <https://github.com/hugen79/NanoVNA-H> |

All four firmwares are tested and working on hardware through this loader.
Every one of them is a NanoVNA-D fork, which is why they all take the same
three-line relink -- and why the project is only possible at all: a
binary-only firmware could not be relocated.

[FatFs](http://elm-chan.org/fsw/ff/) is by ChaN. The emulator is built on
[Unicorn Engine](https://www.unicorn-engine.org/).
