# Changelog

Notable changes per release. Dates are the release date.

The format is loosely [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions are [semantic](https://semver.org/), with the caveat that nothing is
stable yet.

## [0.1.1-alpha] — 2026-12-23

### Fixed

- **Two firmwares could share one settings backup, and one of them was
  restored from the other's.** The `.SET` file was named from the menu name
  cut to 8 characters, so `NanoVNA-D` and `NanoVNA-X` both became
  `NANOVNA-.SET`: whichever was left last wrote the file, and selecting the
  other restored a settings region belonging to a different firmware into it.
  On the one card this has run on, NanoVNA-D's saved calibration had already
  been overwritten. The backup is now named from the image file in
  `INDEX.TXT`, which is 8.3 already and distinct per entry, so a collision
  means two entries naming the same image -- the same firmware. A regression
  test covers it (`t_set_name_collision`), and it fails on the old code.

  **Existing cards:** a `.SET` whose name came from a menu name that differs
  from the image name is now ignored. Rename it to match the image
  (`NANOVNA-.SET` -> `NANOVNAX.SET`) to keep those settings, or delete it and
  let the firmware save fresh ones. Its byte length tells you which firmware
  it belongs to: it is that entry's settings length.

- The state page gained the image file name, so `STATE_VERSION` is 2. A page
  written by an older loader is not valid, which means the menu on the next
  boot and one more firmware write. No stored data is at risk.

## [0.1.0-alpha] — 2026-12-22

First tagged release. **Alpha**: it works on one board, and it rewrites the
flash of a device you paid for on every firmware switch.

### Works, confirmed on hardware

Verified on a **NanoVNA-h4_4.4_ZK**, 21–22 December 2026.

- Boot selector in the first 16 KB of flash, firmwares staged on the microSD
  card, selected at power-on and written to the app slot at `0x08004000`.
- **Four firmwares boot and sweep from the card** —
  [NanoVNA-D](https://github.com/DiSlord/NanoVNA-D) 1.2.52,
  [tinyPFA](https://github.com/erikkaashoek/NanoVNA-D/tree/DMTD),
  [DipStick](https://github.com/HamRadioDude/NanoVNA-DipStick) DT-1.09 and
  [NanoVNA-X](https://github.com/momentics/NanoVNA-X) 0.9.106.
- **Calibration survives a switch away and back** on NanoVNA-D, DipStick and
  NanoVNA-X.
- Each firmware keeps all 7 of its slots. Its settings region is saved to the
  card on the way out and restored on the way back in.
- tinyPFA is excluded from the calibration claim because it has no calibration
  to claim, not because it failed: upstream comments out the CALIBRATE and
  RECALL menus, SAVE SETTINGS and the `cal` shell command, and reduces
  `_cal_data` to one type (`CAL_LOAD`) of four floats. Its 7 slots are still
  live and still restored — reachable with `save`/`recall` over USB and read at
  boot — they just hold measurement setup rather than a swept calibration.
- Fast path: with nothing held, the installed firmware is CRC-checked and
  entered directly, from a chip still in its reset state.
- Three power-on gestures: nothing for the fast path, jog **left or right** for
  the menu, jog **centre** pressed in for the ROM DFU bootloader.
- `tools/add-firmware.sh` takes a git URL or a local tree and produces a
  card-ready image plus its `INDEX.TXT` line, including for forks with
  restructured trees and their own flash layouts.

### Known not to work

- **tinyPFA sometimes comes up with a dark panel on battery.** Intermittent,
  not understood, and not fixed. There is no code difference between tinyPFA's
  and NanoVNA-D's backlight paths — `dac_v1.c` is byte-identical — and the
  loader's own menu lights on battery, so the current reading is a
  state-of-charge effect at the LED converter's start threshold rather than
  anything the boot selector does. See `bootsel/RESULTS.md`.
- **Installing this destroys the factory calibration.** A firmware write
  erases `0x08004000`–`0x08040000` and restores only the chosen firmware's
  settings region; on the first selection nothing has been copied to the card
  yet, so the stock calibration slot at `0x08023800` is lost. The Stage 0
  full-flash backup is the only copy. Later switches round-trip correctly.
- **Recovery from power loss mid-write is untested.** The design intends the
  card plus DFU to cover it, but nobody has pulled the plug during an erase to
  find out.
- Tested on exactly one board. The 4.3 and 4.4 revisions and the Si/MS/ZK
  variants are not known to behave identically.

### Notes and limits

- **No firmware can execute from the card.** The microSD is on SPI and is not
  memory-mapped; this is stage-and-reflash, not multiboot.
- **Prebuilt `.bin` files cannot be used.** Absolute addresses are fixed at link
  time, so every firmware is rebuilt from source. Open source is load-bearing
  here, not a preference.
- **A wrong hardware-variant build is invisible to this project.** The boot
  selector cannot tell one working firmware from another; check RF profile and
  synth type in the firmware's own menus.
- NanoVNA-X fits only at `-Os`, with 2,276 bytes to spare of 100,352. Upstream
  builds it at `-O2`, which overruns a 16 KB loader by 5,604 bytes. A future
  NanoVNA-X release may not fit at all.
- Switching firmware costs a reboot (~1 s) and the fast path costs ~150 ms of
  CRC at 8 MHz. Both are deliberate: they buy a single handover path, performed
  from reset state, rather than two that can drift apart.

### Fixed during bring-up

Written up with the wrong theories intact in `bootsel/RESULTS.md`:

- The loader had no backlight code at all — the panel is DAC1 channel 2 on PA5,
  not a GPIO.
- The jog switch polarity was inverted in the loader *and* in the emulator, so
  the model enforced the bug.
- The menu dismissed itself when the boot gesture was still held; the menu now
  acts on press edges with every previous state seeded as pressed.
- `jump_to_app()` carried ~40 lines of teardown that extinguished the backlight
  and, on at least one firmware, broke the handover. The fast path now runs
  before `clock_init()` and there is no teardown.
- `fwinfo.py` assumed every fork packs its settings region against the top of
  flash. NanoVNA-X does not, and the wrong address would have destroyed
  calibration slot 0 on every switch while leaving slots 2–6 intact.
- The loader's stack top sat exactly on tinyPFA's DFU breadcrumb at
  `0x20009FF0`. A false trigger needed `0xDEADBEEF` precisely, so nothing had
  broken, but the failure mode was a silent jump into the ROM bootloader.
- `shots.py` still held the centre press as its boot gesture after centre became
  the DFU hatch, so it produced entirely black screenshots while the older
  committed images continued to look correct.

[0.1.1-alpha]: https://github.com/Damien0505/nanovna-h4-bootsel/releases/tag/v0.1.1-alpha
[0.1.0-alpha]: https://github.com/Damien0505/nanovna-h4-bootsel/releases/tag/v0.1.0-alpha
