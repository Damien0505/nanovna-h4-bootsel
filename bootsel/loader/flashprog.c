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
 * Derived from NANOVNA_STM32_F303/flash.c in NanoVNA-D.
 * NanoVNA-D is Copyright (C) 2019-2024 Dmitry (DiSlord) and
 * 2016-2019 TAKAHASHI Tomohiro (TTRFTECH), GPL-3.0-or-later.
 */
/* Flash erase/program for the boot selector.
 *
 * Derived from NANOVNA_STM32_F303/flash.c, with three deliberate changes:
 *   - the busy wait masks SR instead of comparing the whole register
 *     (the original `while (FLASH->SR == FLASH_SR_BSY)` drops out early the
 *     moment EOP or an error bit is set alongside BSY);
 *   - error flags (PGERR, WRPERR) are checked and reported, because here a
 *     silent failure leaves an unbootable app slot;
 *   - sizes are uint32_t: the original uint16_t caps a transfer at 64 KB and
 *     DipStick's image is 141 KB.
 *
 * Writing flash while executing from flash is fine on this part: single bank,
 * the core just stalls. The stock firmware already does it for cal data. */
#include "board.h"
#include "flashprog.h"

#define FLASH_SR_ERRORS (FLASH_SR_PGERR | FLASH_SR_WRPERR)

static flash_err_t wait_idle(void) {
    while (FLASH->SR & FLASH_SR_BSY) { }
    if (FLASH->SR & FLASH_SR_PGERR)  { FLASH->SR = FLASH_SR_PGERR;  return FLASH_ERR_PROG; }
    if (FLASH->SR & FLASH_SR_WRPERR) { FLASH->SR = FLASH_SR_WRPERR; return FLASH_ERR_WRP; }
    if (FLASH->SR & FLASH_SR_EOP)    { FLASH->SR = FLASH_SR_EOP; }
    return FLASH_OK;
}

void flash_unlock(void) {
    if (FLASH->CR & FLASH_CR_LOCK) {
        FLASH->KEYR = FLASH_KEY1;
        FLASH->KEYR = FLASH_KEY2;
    }
}

void flash_lock(void) {
    FLASH->CR |= FLASH_CR_LOCK;
}

flash_err_t flash_erase_range(uint32_t addr, uint32_t len) {
    if (addr % FLASH_PAGE_SIZE) return FLASH_ERR_ALIGN;
    flash_unlock();
    const uint32_t end = addr + len;
    for (; addr < end; addr += FLASH_PAGE_SIZE) {
        flash_err_t e = wait_idle();
        if (e) return e;
        FLASH->CR |= FLASH_CR_PER;
        FLASH->AR  = addr;
        FLASH->CR |= FLASH_CR_STRT;
        e = wait_idle();
        FLASH->CR &= ~FLASH_CR_PER;
        if (e) return e;
    }
    return FLASH_OK;
}

/* src need not be aligned; len is rounded up to a half-word. The caller has
 * already erased the range -- this does not erase, so a sector can be filled
 * by several calls (which is how an image is streamed from the card). */
flash_err_t flash_program(uint32_t addr, const void *src, uint32_t len) {
    if (addr & 1U) return FLASH_ERR_ALIGN;
    const uint8_t *s = (const uint8_t *)src;
    flash_unlock();
    for (uint32_t i = 0; i < len; i += 2) {
        /* Build the half-word byte-wise: the SD buffer is not guaranteed to
         * be half-word aligned, and an unaligned 16-bit load would fault. */
        uint16_t w = (uint16_t)s[i];
        w |= (uint16_t)((i + 1 < len) ? s[i + 1] : 0xFF) << 8;

        flash_err_t e = wait_idle();
        if (e) return e;
        FLASH->CR |= FLASH_CR_PG;
        *(volatile uint16_t *)(addr + i) = w;
        e = wait_idle();
        FLASH->CR &= ~FLASH_CR_PG;
        if (e) return e;
        if (*(volatile uint16_t *)(addr + i) != w) return FLASH_ERR_VERIFY;
    }
    return FLASH_OK;
}

bool flash_is_blank(uint32_t addr, uint32_t len) {
    const volatile uint16_t *p = (const volatile uint16_t *)addr;
    for (uint32_t i = 0; i < len / 2; i++)
        if (p[i] != 0xFFFF) return false;
    return true;
}

/* ---- CRC32 (IEEE 802.3, reflected), table-free to save flash ---- */
uint32_t crc32_update(uint32_t crc, const void *data, uint32_t len) {
    const uint8_t *p = (const uint8_t *)data;
    while (len--) {
        crc ^= *p++;
        for (int k = 0; k < 8; k++)
            crc = (crc >> 1) ^ (0xEDB88320U & (uint32_t)(-(int32_t)(crc & 1U)));
    }
    return crc;
}

uint32_t crc32_mem(const void *data, uint32_t len) {
    return crc32_update(0xFFFFFFFFU, data, len) ^ 0xFFFFFFFFU;
}
