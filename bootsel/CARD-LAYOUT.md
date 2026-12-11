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

## INDEX.TXT

One firmware per line. Blank lines and lines starting with `#` are ignored.
Fields are separated by `|`:

```
# name | file | settings start | settings length
NanoVNA-D | NANOVNAD.BIN | 0x08023800 | 0x1C800
tinyPFA   | TINYPFA.BIN  | 0x08023800 | 0x1C800
DipStick  | DIPSTICK.BIN | 0x0802D800 | 0x12800
```

- **name** -- shown in the menu, up to 19 characters. Its first 8 characters,
  sanitised, also name the `.SET` backup file, so keep the first 8 distinct.
- **file** -- the image in `/FIRMWARE/`.
- **settings start / length** -- the flash range that firmware uses for its
  configuration and calibration. The loader saves this range to the card before
  overwriting the slot and restores it when that firmware comes back, which is
  what lets each firmware keep its own calibrations. A line whose range falls
  outside `0x08004000`-`0x08040000` is rejected.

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
