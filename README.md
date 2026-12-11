# NanoVNA-H4 SD-card boot selector

Run several firmwares on one NanoVNA-H4 and pick one at power-on from the
microSD card, instead of reflashing from a PC each time. Targets
[NanoVNA-D](https://github.com/DiSlord/NanoVNA-D) (DiSlord),
[tinyPFA](https://github.com/erikkaashoek/NanoVNA-D/tree/DMTD) (Erik Kaashoek,
the `DMTD` branch) and
[DipStick](https://github.com/HamRadioDude/NanoVNA-DipStick).

**Status: not yet run on hardware.** The design is verified on paper and in an
emulator; the device is in transit. Nothing here has touched a real H4.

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
state page and jumps, without reading the card or lighting the panel. Holding
the jog switch brings up a menu. Changing firmware takes about 5-7 seconds and
carries that firmware's calibration data to and from the card, so each one
keeps its own calibrations.

## Documentation

| Document | What |
|---|---|
| [bootsel/DESIGN.md](bootsel/DESIGN.md) | the design, with the verified flash maps |
| [bootsel/RESULTS.md](bootsel/RESULTS.md) | the relink experiment and what it proved |
| [bootsel/CARD-LAYOUT.md](bootsel/CARD-LAYOUT.md) | what goes on the SD card, and `INDEX.TXT` |
| [bootsel/loader/README.md](bootsel/loader/README.md) | the loader: footprint, files, design notes |
| [bootsel/sim/README.md](bootsel/sim/README.md) | the emulator: what is and is not modelled |

## What is in here

```
bootsel/loader/     the boot selector itself: bare metal, no ChibiOS, 10,788 B
bootsel/sim/        a partial STM32F303 emulator that runs the real binary
bootsel/tools/      relink.sh, verify.py, buildtest.sh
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

# 3. relink each firmware to 0x08004000 and build
for n in nanovna-d dipstick tinypfa; do
  rm -rf work-$n && cp -r ref-$n work-$n && rm -rf work-$n/build
  bash bootsel/tools/relink.sh work-$n 0x08004000
done
(cd work-nanovna-d && make TARGET=F303 -j4)
(cd work-dipstick  && make TARGET=F303 -j4)
(cd work-tinypfa   && make TARGET=F303 -j4 \
   USE_OPT="-Og -fno-inline-small-functions -ggdb -fomit-frame-pointer \
-falign-functions=16 --specs=nano.specs -fstack-usage -std=c11 -ffast-math \
-fsingle-precision-constant -Wno-incompatible-pointer-types")
python bootsel/tools/verify.py

# 4. the loader
(cd bootsel/loader && make)

# 5. the emulator
pip install unicorn
(cd bootsel/sim && python -u test_boot.py)
```

`rm -rf work-$n/build` matters: `cp -r` gives every file the same mtime, so make
reports success without rebuilding and you silently verify the old binary.

## Licence

**GPL-3.0-or-later.** The loader ports code from NanoVNA-D, which is GPLv3, so
this is a derivative work and carries the same licence:

- `bootsel/loader/sd.c` is a port of the SD section of NanoVNA-D's `lcd.c`
- `bootsel/loader/flashprog.c` derives from `NANOVNA_STM32_F303/flash.c`
- `bootsel/loader/lcd.c` uses NanoVNA-D's ST7796S init sequence verbatim

`bootsel/loader/fatfs/` is [FatFs](http://elm-chan.org/fsw/ff/) R0.14b,
Copyright (C) 2021 ChaN, under its own permissive licence, which is retained in
the files. Only `ffconf.h` and the config include in `ff.h` are changed.

## Credit

The hard parts of this hardware were worked out by other people: DiSlord
(NanoVNA-D), Erik Kaashoek (tinyPFA and much else), hugen79 (the H4 itself) and
HamRadioDude (DipStick). This repository only adds a loader in front of them.
