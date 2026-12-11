# Partial NanoVNA-H4 emulator

Runs the real compiled `bootsel.bin` on an emulated STM32F303CC so the loader
can be exercised before the hardware arrives. Built on
[Unicorn](https://www.unicorn-engine.org/) (`pip install unicorn`), which is a
QEMU-derived CPU emulator with no peripheral models -- the peripherals here are
written from the reference manual.

There is no off-the-shelf option: Renode has no STM32F303 platform (only F103
and the F4xx family), and QEMU's STM32 support does not cover this part. Running
the real binary is in any case a better test than a host build of the same
source, because it tests what would actually be flashed.

## What is modelled

| Peripheral | Fidelity |
|---|---|
| Cortex-M4 core | Unicorn, `UC_CPU_ARM_CORTEX_M4`, Thumb |
| Flash controller | unlock, page erase, half-word program, PGERR; **erase-before-write enforced** |
| Flash array | 256 KB, readable as memory; stores only reach it through the controller |
| RCC | enough that HSE/PLL/HSI switching completes; `SWS` mirrors `SW` |
| GPIO A/B | MODER/PUPDR/ODR/BSRR, and IDR driven by a jog-input script |
| SPI1 | byte exchange, routed to the SD card or the LCD by chip select |
| SD card | SPI mode: CMD0/8/16/17/24/55/41/58, SDHC block addressing, backed by a FAT16 image |
| ST7796S | command/data split, CASET/RASET/RAMWR; captures the panel to PNG |
| DWT | `CYCCNT` as the loader's time base, advanced per read |

## What is not modelled, and why that is fine

The si5351/MS5351 synth, the TLV320AIC3204 codec, USB, DMA and the interrupt
controller. The boot selector uses none of them. **This cannot run the
application firmwares** and cannot produce a meaningful RF measurement -- it is
a test bench for the loader, not a NanoVNA simulator.

## Files

| File | What |
|---|---|
| `h4sim.py` | the emulator: peripheral models and the CPU wiring |
| `fat16.py` | builds a FAT16 image in memory (no `mkfs` on this host) |
| `symbols.py` | reads the loader ELF so failures can be named |
| `boot.py` | one emulated power-on, with `die()` trapped and reported |
| `test_boot.py` | the test cases |

## Running

```bash
cd ../loader && make && cd ../sim
python -u test_boot.py
```

Slow -- minutes, not seconds. A full-screen redraw is 153,600 pixels, and every
pixel costs four MMIO callbacks into Python. That is the price of modelling SPI
honestly at byte level; nothing in the loader is wrong about it.

## A bug this found in the emulator, not the loader

The first run hung in `spi_drain()`. The model was reporting `SPI_SR_RXNE`
permanently set, so the FIFO-drain loop could never exit. `spi_drain()` is
correct on silicon -- `RXNE` is transfer-driven there. Worth recording because
it is the failure mode to expect from a hand-written peripheral model: the
emulator is guilty until proven otherwise.
