/*
 * nanovna-h4-bootsel -- SD-card firmware selector for the NanoVNA-H4.
 * Copyright (C) 2026 Damien (github.com/Damien0505)
 *
 * This program is free software: you can redistribute it and/or modify it under
 * the terms of the GNU General Public License as published by the Free Software
 * Foundation, either version 3 of the License, or (at your option) any later
 * version.
 *
 * This program is distributed in the hope that it will be useful, but WITHOUT
 * ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
 * FOR A PARTICULAR PURPOSE.  See the GNU General Public License for more
 * details.  You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <https://www.gnu.org/licenses/>.
 *
 * Pin names taken from NANOVNA_STM32_F303/board.h in NanoVNA-D.
 * NanoVNA-D is Copyright (C) 2019-2024 Dmitry (DiSlord) and
 * 2016-2019 TAKAHASHI Tomohiro (TTRFTECH), GPL-3.0-or-later.
 */
/* NanoVNA-H4 (STM32F303CCT6) pin map and flash layout, for the boot selector.
 * Pin names taken from NANOVNA_STM32_F303/board.h in the NanoVNA-D tree. */
#ifndef BOARD_H
#define BOARD_H

#include "stm32f3xx.h"
#include <stdint.h>
#include <stdbool.h>

/* ---- shared SPI1 bus: PB3 SCK, PB4 MISO, PB5 MOSI ---- */
#define BUS_SPI         SPI1
#define PIN_SPI_SCLK    3
#define PIN_SPI_MISO    4
#define PIN_SPI_MOSI    5

/* ---- LCD (ST7796S): PB6 CS, PB7 CD, PA15 RESET ---- */
#define PIN_LCD_CS      6
#define PIN_LCD_CD      7
#define PIN_LCD_RESET   15

/* ---- LCD backlight: PA5, driven by DAC1 channel 2 ----
 * Not a GPIO.  NanoVNA-D's lcd_setBrightness() maps 0..100 onto DAC counts
 * 700..4000 (ui.c), and DEFAULT_BRIGHTNESS is 70, so 70 -> 3010.  Match it,
 * so the loader's screen is the same brightness as the firmware's. */
#define PIN_LCD_BL      5
#define BL_DAC_DEFAULT  3010U

/* ---- SD card: PB11 CS ---- */
#define PIN_SD_CS       11

/* ---- jog switch / button on port A ---- */
#define PIN_BUTTON      0
#define PIN_LEVER1      1   /* jog one way   */
#define PIN_PUSH        2   /* jog press     */
#define PIN_LEVER2      3   /* jog other way */

#define LCD_W           480
#define LCD_H           320

/* ---- flash layout (see bootsel/DESIGN.md) ---- */
#define FLASH_BASE_ADDR 0x08000000U
#define FLASH_END_ADDR  0x08040000U
#define FLASH_PAGE_SIZE 0x800U
#define STATE_PAGE_ADDR 0x08003800U
#define APP_BASE_ADDR   0x08004000U

/* GPIO helpers: BSRR is atomic and needs no read-modify-write. */
#define GPIO_SET(port, pin)   ((port)->BSRR = (1U << (pin)))
#define GPIO_CLR(port, pin)   ((port)->BSRR = (1U << ((pin) + 16)))
#define GPIO_GET(port, pin)   (((port)->IDR >> (pin)) & 1U)

#endif
