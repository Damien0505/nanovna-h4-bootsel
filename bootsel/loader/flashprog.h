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
#ifndef FLASHPROG_H
#define FLASHPROG_H
#include <stdint.h>
#include <stdbool.h>

typedef enum {
    FLASH_OK = 0,
    FLASH_ERR_ALIGN,
    FLASH_ERR_PROG,
    FLASH_ERR_WRP,
    FLASH_ERR_VERIFY,
} flash_err_t;

void        flash_unlock(void);
void        flash_lock(void);
flash_err_t flash_erase_range(uint32_t addr, uint32_t len);
flash_err_t flash_program(uint32_t addr, const void *src, uint32_t len);
bool        flash_is_blank(uint32_t addr, uint32_t len);

uint32_t    crc32_update(uint32_t crc, const void *data, uint32_t len);
uint32_t    crc32_mem(const void *data, uint32_t len);
#endif
