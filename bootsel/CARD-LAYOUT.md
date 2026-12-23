# What goes on the microSD card

Format the card FAT16 or FAT32 and create a `FIRMWARE` directory. Names must be
8.3 -- the loader builds without long-filename support, because the tables cost
more flash than the loader has to spare.

```
/FIRMWARE/
    INDEX.TXT        the menu, and where each firmware keeps its settings
    NANOVNAD.BIN     DiSlord NanoVNA-D,   relinked to 0x08004000
    TINYPFA.BIN      tinyPFA (DMTD),      relinked to 0x08004000
    DIPSTICK.BIN     DipStick,            relinked to 0x08004000
    NANOVNAD.SET     written by the loader -- calibration backup
    TINYPFA.SET      written by the loader
    DIPSTICK.SET     written by the loader
```

The `.BIN` files must be the **relinked** builds from `tools/relink.sh`. A stock
image linked at `0x08000000` will not run from the slot and the loader cannot
tell the difference by looking -- it checks the length and the CRC32, not the
link address.

Since the loader cannot catch that, check the card before you trust it:

```bash
python -u ../sim/diag.py card /path/to/card/FIRMWARE
```

It boots every image in the directory under emulation and reports whether each
one reaches the slot, keeps `SCB->VTOR` at the slot base, and is named in
`INDEX.TXT`. A stock image fails it on the reset vector alone. This is the only
check that looks at the bytes that will actually be flashed rather than at a
build tree.

## Adding a firmware: one command

`tools/add-firmware.sh` does the whole job -- clone or copy, relink, build,
work out the settings region, verify the result and write the card:

```bash
export PATH="<repo>/toolchain/bin:$PATH"

# from a git URL
bash bootsel/tools/add-firmware.sh https://github.com/DiSlord/NanoVNA-D.git \
     --name NanoVNA-D --card /d

# from a tree you already have
bash bootsel/tools/add-firmware.sh ../some-fork --name MyFork --card /d
```

It prints the `INDEX.TXT` line and, with `--card`, copies the image and
updates the index in place -- replacing the line for that name if it is
already there rather than adding a second one.

Options: `--branch`, `--name`, `--file`, `--version`, `--out`, `--card`,
`--base`, `--keep`. Run it with no arguments for the list.

**It only works on F303 forks of NanoVNA-D** -- it checks for `hardware.h`,
`NANOVNA_STM32_F303/STM32F303xC.ld` and `board.c` and refuses otherwise.
NanoVNA-F and the NanoVNA2 firmwares are different hardware and different
build systems.

**There is no way to do this to a prebuilt `.bin`.** A firmware's absolute
addresses are fixed when it is linked, so moving it off `0x08000000` means
rebuilding from source. That is the whole reason this project needs the
firmwares to be open source.

Before it writes anything, the script checks the built image: that the initial
stack pointer lands in RAM, that the reset vector is inside the app slot (so
the relink actually took), and that the image does not overrun its own
settings region. Any of those failing stops it.

## INDEX.TXT

One firmware per line. Blank lines and lines starting with `#` are ignored.
Fields are separated by `|`:

```
# name | file | settings start | settings length | version
NanoVNA-D | NANOVNAD.BIN | 0x08023800 | 0x1C800 | 1.2.52
tinyPFA   | TINYPFA.BIN  | 0x08023800 | 0x1C800 | DMTD-0729
DipStick  | DIPSTICK.BIN | 0x0802D800 | 0x12800 | DT-2.01
```

- **name** -- shown in the menu, up to 19 characters. Free text: it names
  nothing on the card, so two entries may share any part of it.
- **file** -- the image in `/FIRMWARE/`. It also names the `.SET` backup:
  `NANOVNAD.BIN` saves to `NANOVNAD.SET`. Two entries share a backup only
  if they name the same image, when they are the same firmware anyway.
  (Until v0.1.1-alpha the backup was named from the menu name cut to 8
  characters, so `NanoVNA-D` and `NanoVNA-X` shared one file and one of
  them was restored from the other's settings. See RESULTS.md.)
- **settings start / length** -- the flash range that firmware uses for its
  configuration and calibration. The loader saves this range to the card before
  overwriting the slot and restores it when that firmware comes back, which is
  what lets each firmware keep its own calibrations. A line whose range falls
  outside `0x08004000`-`0x08040000` is rejected.

- **version** -- optional, up to 11 characters, shown greyed on the right of
  the menu row. Omit the field and the row simply has no version.

### Why the version is declared and not read out of the image

Every one of these firmwares does embed a `"Version: "` string, so the loader
could in principle read it rather than trust the index. It does not, for three
measured reasons:

- **tinyPFA has none.** Its `#define VERSION` is commented out, so the binary
  literally contains `Version:  [p:401, ...`.
- **DipStick reports the wrong one.** It says `1.2.52`, the NanoVNA-D base
  version it is forked from, not its own DT-2.01.
- **It would be slow.** The string sits 62-84% of the way into each image, so
  the loader would have to read most of 90-144 KB per entry -- around 330 KB
  off the card -- before it could draw the menu.

So this field is a label you maintain, and it can drift from the image if you
update one and not the other. Keeping them in step is on you.

Up to 8 entries. The values above are correct for the current releases; if you
change `SAVEAREA_MAX` or `SAVE_PROP_CONFIG_SIZE` in a firmware, recompute
`settings start` as `0x08040000 - SAVE_FULL_AREA_SIZE`.

## Using it

- **Normal power-on** -- boots whatever is in the slot. The loader checks the
  slot's CRC32 against the state page and jumps; it does not read the card and
  does not light the panel. No added delay worth measuring.
- **Hold the jog switch while powering on** -- the menu appears. Jog to move,
  press to boot. The entry already installed is marked `*`; picking it boots
  straight away with no reflash.
- **Switching** -- about 5-7 seconds: erase the app region, write the new image
  from the card, restore that firmware's settings.

If the loader cannot find the card, the index, or the image, it says so on
screen and stops. Jumpering BOOT0 to Vdd at power-on still reaches the STM32 ROM
DFU bootloader, which cannot be erased, so a USB reflash always gets you back.
