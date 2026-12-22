# NanoVNA-H4 SD-card boot selector

Goal: keep NanoVNA-D, tinyPFA and DipStick on the microSD card and pick one at
power-on, instead of reflashing from a PC each time.

- [DESIGN.md](DESIGN.md) — the design, with the verified flash maps.
- [RESULTS.md](RESULTS.md) — the relink experiment and what it proved.

## Layout of this directory tree

| Path | What |
|---|---|
| `../ref-nanovna-d` | DiSlord/NanoVNA-D, unmodified |
| `../ref-dipstick` | HamRadioDude/NanoVNA-DipStick, unmodified |
| `../ref-tinypfa` | erikkaashoek/NanoVNA-D branch `DMTD` (= tinyPFA), unmodified |
| `../ref-nanovna-x` | momentics/NanoVNA-X, unmodified (restructured tree) |
| `../work-*` | the same four, relinked to `0x08004000` and built |
| `../toolchain` | Arm GNU 14.2.Rel1, self-contained |
| `tools/relink.sh` | applies the two-line relink patch to a tree |
| `tools/verify.py` | checks every built image: footprint, overlap, vectors |
| `tools/buildtest.sh` | builds a tree and reports its footprint |
| `artifacts/` | the built images |

## Reproducing

```bash
export PATH="/f/Github/NanoVNA-H4/toolchain/bin:$PATH"
cd /f/Github/NanoVNA-H4
for n in nanovna-d dipstick tinypfa; do
  rm -rf work-$n && cp -r ref-$n work-$n && rm -rf work-$n/build
  bash bootsel/tools/relink.sh work-$n 0x08004000
done
cd work-nanovna-d && make TARGET=F303 -j4 && cd ..
cd work-dipstick  && make TARGET=F303 -j4 && cd ..
cd work-tinypfa   && make TARGET=F303 -j4 \
  USE_OPT="-Og -fno-inline-small-functions -ggdb -fomit-frame-pointer \
-falign-functions=16 --specs=nano.specs -fstack-usage -std=c11 -ffast-math \
-fsingle-precision-constant -Wno-incompatible-pointer-types" && cd ..
python -I bootsel/tools/verify.py
```

`rm -rf work-$n/build` matters: `cp -r` gives every file the same mtime, so make
would report success without rebuilding.

## Status

Relink verified for all four, and **three of the four run on hardware**
(NanoVNA-X is built and emulator-clean but not yet flashed): confirmed on a
NanoVNA-h4_4.4_ZK on 21 December 2026, booting from the SD card via the loader,
on USB and on battery. A NanoVNA-D calibration survived switching firmware and
back. See [RESULTS.md](RESULTS.md) for what broke on the way and why.
