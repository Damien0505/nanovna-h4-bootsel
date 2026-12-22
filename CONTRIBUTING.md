# Contributing

Thanks for looking. This is a small, young project that rewrites the flash of a
device people paid for, so the rules below lean towards evidence and away from
speed. Most of them exist because something here already went wrong in exactly
that way.

## Before anything else: what this is

A boot selector for the NanoVNA-H4 that keeps several firmwares on the microSD
card and reflashes the device from it on demand. The card is on SPI and is not
memory-mapped, so **no firmware can ever execute from the card** — this is
stage-and-reflash, not multiboot, and nothing will change that.

**It is alpha.** It erases and reprograms everything above `0x08004000` on every
switch. A bug in it costs a user their calibration at best and a trip to DFU at
worst. Please treat a change here as you would a bootloader change, because it
is one.

## Licence

**GPL-3.0-or-later, and this is not negotiable.** The loader ports real code
from NanoVNA-D (DiSlord / TTRFTECH): `flashprog.c`, `sd.c`, `lcd.c`'s ST7796S
init sequence and `board.h`'s pin names. Those files carry their provenance in
their headers. Contributions must be compatible, and please do not add code you
cannot licence this way.

`bootsel/loader/fatfs/` is ChaN's FatFs under its own permissive licence. Leave
its headers alone.

By contributing you agree your work is licensed under GPL-3.0-or-later.

## Building and testing

```sh
export PATH="<repo>/toolchain/bin:$PATH"     # Arm GNU 14.2.Rel1
cd bootsel/loader && make                    # must fit 14,336 bytes
```

Everything below must pass before you open a pull request. None of it needs
hardware:

```sh
python bootsel/sim/test_boot.py              # the loader, under emulation
python bootsel/tools/verify.py               # image footprints and vectors
python bootsel/sim/diag.py check             # every firmware keeps VTOR right
python bootsel/sim/diag.py card <FIRMWARE>   # a prepared card, if you have one
python bootsel/sim/shots.py                  # regenerate the README screenshots
```

If you change anything the panel draws, re-run `shots.py` **and look at the
PNGs**. It once produced six entirely black frames for weeks without failing,
because the images in git were older and still looked right.

## The rules that matter

### 1. Say what you actually verified

This is the big one. The emulator cannot tell you whether a relinked firmware
runs: there is no si5351, no codec, no interrupts. It is good for exactly one
class of question — register writes before interrupts are needed — and that is
how the `CORTEX_VTOR_INIT` bug was found.

So: **never describe an emulator result as working on hardware.** Write down
which it was. If you did not test on hardware, say so plainly; "not tested on
hardware" is a perfectly good state for a pull request to be in.

### 2. One trial does not settle an intermittent fault

Recorded here the hard way. A firmware was reported as booting on battery on
the strength of a single successful power-on, twice, and both times the fault
came back. If a symptom is intermittent, a pass is not evidence — say how many
times you tried.

### 3. `RESULTS.md` is a dated log, not documentation

It records what was believed on a given day, including the wrong theories and
the fixes that turned out to be wrong. **Annotate, do not rewrite.** If an
entry is superseded, add a dated note pointing at what replaced it. The wrong
turns are most of its value; silently correcting them makes the project look
like it never guessed.

### 4. Suspect the emulator model before the firmware

Every emulator "failure" in this project so far has been a hand-written
peripheral model, not the code under test. Most recently a firmware appeared to
hang in `__early_init`; it was waiting on `RCC->CSR` `LSIRDY`, which the model
did not implement. Check the model first. It costs ten minutes and has been
right every time.

### 5. Read a firmware's flash layout from its own macros

Never infer it. `fwinfo.py` assumed every fork packs its settings against the
top of flash; NanoVNA-X anchors to its own `FLASH_CALIBRATION_SECTOR_START`,
28 KB lower. The returned address is used **both** as the ceiling for the image
and as the byte range saved to the card, so a wrong value destroys calibration
on the way back while the firmware boots perfectly. In that case it would have
taken out cal slot 0 entirely and left slots 2–6 and the config block intact —
i.e. the default slot breaks and everything else looks fine.

The rule: `settings_start` is the **lowest address the firmware persists
anything to**, including pages outside its calibration region, and
`settings_len` always runs to the top of flash.

### 6. `-DCORTEX_VTOR_INIT` must never land inside a Makefile conditional

`relink.sh` appends it, and ChibiOS `port_init()` zeroes `SCB->VTOR` without
it. A build missing it does not fail loudly: the board comes up with the
backlight on, nothing drawn and no USB. The anchor tracks `if*/endif` nesting
and refuses rather than guess — keep it that way.

### 7. The loader hands over from reset state, and only once

The fast path runs **before `clock_init()`**, so the application is entered from
a chip still in its reset state — which is what the 44-byte trampoline does, and
the trampoline is the only handover ever proven on hardware. The menu path does
not jump at all; it writes the state page and calls `NVIC_SystemReset()` so the
fast path performs the handover.

Do not add a second handover, and do not add teardown code to `jump_to_app()`.
The teardown is what the restructure removed, and it existed only because the
loader used to configure everything before deciding whether to hand over.

Related, and already established: **the loader cannot hand a lit panel to an
application.** ChibiOS `hal_lld_init()` does `rccResetAPB1(0xFFFFFFFF)`, which
resets DAC1 and drops the backlight before any firmware's `ui_init()` runs.
Please do not re-propose pre-lighting; it has been tried.

### 8. Do not break the DFU escape hatch

`enter_rom_dfu_if_held()` runs first, before the clock, the panel or the card,
and reaching the ROM bootloader must never depend on the loader being
otherwise healthy. It is the only way back when the app slot is empty or
corrupt. The ROM at `0x1FFFD800` cannot be erased; that is the whole safety
story.

### 9. Fit in 14,336 bytes

`0x08000000..0x08003800`, with the state page at `0x08003800`. The build prints
the budget. If a change needs more, that is a design conversation, not a
linker-script edit — every firmware would have to be relinked and every user
would have to reflash all of them.

## Adding a firmware

Use the tool; do not hand-patch a tree:

```sh
bootsel/tools/add-firmware.sh <git-url|path> --name "Name" --card /k
```

It relinks, builds, verifies the reset vector landed in the slot, and writes the
`INDEX.TXT` line. Hardware variants go through `--make`, e.g.
`--make RF_PROFILE=ZK`.

Two things worth knowing:

- **A prebuilt `.bin` cannot be used.** Absolute addresses are fixed at link
  time, so every firmware must be rebuilt from source. Open source is
  load-bearing for this project, not a preference.
- **A wrong hardware variant is invisible here.** The boot selector cannot tell
  one working firmware from another, so nothing in this repo will catch a build
  made for the wrong RF front end. Check it on the device, in the firmware's own
  menus.

## Reporting a bug

The loader draws its version in the top right of every screen — please include
it.

For anything involving a blank display, **the single most useful thing you can
tell us is whether the backlight is on**:

- **Backlight on, nothing drawn** — the vector table is wrong, or the handover
  is. Software.
- **Completely dark, no backlight at all** — power, or the LED boost converter
  failing to start. Not software.

That one distinction has resolved most of the faults in this project's history,
and it cannot be recovered after the fact. Please check it in a dark room
before you power-cycle.

Also useful: USB or battery, which boot route (fast path or chosen from the
menu), which firmware was installed before, and how many times you tried.

## Pull requests

- Explain **why**, not just what. The commit log here is part of the record;
  several commits exist to document a fix that was wrong, and they were kept
  deliberately.
- One concern per pull request.
- Match the surrounding style. Comments explain the reasoning, especially where
  something non-obvious is load-bearing.
- Say what you tested it on, and what you did not.

## Conduct

Be decent. Assume the other person is trying to help and has less context than
you do. Technical disagreement is welcome; be hard on the problem and easy on
the person. Harassment, personal attacks and bad-faith argument are not welcome
and will be dealt with by the maintainer.
