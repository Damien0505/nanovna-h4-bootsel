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
#ifndef SD_LOADER_H
#define SD_LOADER_H
#include <stdint.h>
#include <stdbool.h>
#define SD_SECTOR_SIZE 512
bool sd_init(void);
bool sd_ready(void);
bool sd_read(uint32_t sector, uint8_t *buf, uint32_t count);
bool sd_write(uint32_t sector, const uint8_t *buf, uint32_t count);
#endif
