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
 */
#ifndef HAL_LOADER_H
#define HAL_LOADER_H
#include <stdint.h>
#include <stdbool.h>

#define SPI_BR_DIV2   (0U)
#define SPI_BR_DIV4   (1U << 3)
#define SPI_BR_DIV8   (2U << 3)
#define SPI_BR_DIV16  (3U << 3)
#define SPI_BR_DIV32  (4U << 3)
#define SPI_BR_DIV64  (5U << 3)
#define SPI_BR_DIV128 (6U << 3)
#define SPI_BR_DIV256 (7U << 3)

void     clock_init(void);
void     gpio_init(void);
void     jog_input_init(void);
void     backlight_init(void);
void     spi_init(void);
void     spi_set_speed(uint32_t br);
uint8_t  spi_xfer(uint8_t out);
void     spi_write(const uint8_t *p, uint32_t n);
void     spi_read(uint8_t *p, uint32_t n);
void     spi_drain(void);

void     delay_us(uint32_t us);
void     delay_ms(uint32_t ms);
uint32_t now_us(void);
uint32_t cycles_now(void);
bool     timed_out(uint32_t start_cycles, uint32_t ms);
#endif
