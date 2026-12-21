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
 * Ported from the SD card section of NanoVNA-D's lcd.c.
 * NanoVNA-D is Copyright (C) 2019-2024 Dmitry (DiSlord) and
 * 2016-2019 TAKAHASHI Tomohiro (TTRFTECH), GPL-3.0-or-later.
 */
/* SPI-mode SD card driver for the boot selector.
 *
 * Ported from the SD section of NanoVNA-D's lcd.c (lines ~1143-1688), with
 * ChibiOS PAL/systick calls replaced by direct BSRR writes and the DWT time
 * base, DMA dropped (the loader has no deadlines worth the flash), and the
 * data CRC16 dropped on read -- a bad image is caught by the whole-image
 * CRC32 in the manifest, which is a stronger check than per-sector CRC16.
 *
 * The card shares SPI1 with the LCD, so every access must leave the bus
 * drained and both chip selects high. */
#include "board.h"
#include "hal.h"
#include "sd.h"

#define CMD0    (0x40+0)    /* GO_IDLE_STATE     */
#define CMD1    (0x40+1)    /* SEND_OP_COND      */
#define CMD8    (0x40+8)    /* SEND_IF_COND      */
#define CMD12   (0x40+12)   /* STOP_TRANSMISSION */
#define CMD16   (0x40+16)   /* SET_BLOCKLEN      */
#define CMD17   (0x40+17)   /* READ_SINGLE_BLOCK */
#define CMD24   (0x40+24)   /* WRITE_BLOCK       */
#define CMD55   (0x40+55)   /* APP_CMD           */
#define CMD58   (0x40+58)   /* READ_OCR          */
#define ACMD41  (0xC0+41)   /* SEND_OP_COND (app) */

#define R1_IDLE        0x01
#define R1_NOT_R1      0x80
#define R1_CRC_ERROR   0x08
#define R1_ERASE_RESET 0x02
#define R1_ERR_ERASE   0x10

#define TOKEN_START_BLOCK 0xFE
#define TOKEN_ACCEPTED    0x05

#define CT_SD1   0x01
#define CT_SD2   0x02
#define CT_MMC   0x03
#define CT_BLOCK 0x08
#define CT_POWER 0x80

#define OCR_CAPACITY 0x40000000U
/* The card returns OCR big-endian; byte-swap to compare against our constant. */
#define OCR_SWAP(d) ((((d)&0xFFU)<<24)|(((d)&0xFF00U)<<8)|(((d)&0xFF0000U)>>8)|(((d)&0xFF000000U)>>24))

#define SD_CS_LOW()   GPIO_CLR(GPIOB, PIN_SD_CS)
#define SD_CS_HIGH()  GPIO_SET(GPIOB, PIN_SD_CS)
#define LCD_CS_HIGH() GPIO_SET(GPIOB, PIN_LCD_CS)

static uint8_t card_status;

static void sd_select(uint32_t speed) {
    LCD_CS_HIGH();              /* never two devices on the bus at once */
    spi_drain();
    spi_set_speed(speed);
    SD_CS_LOW();
}

static void sd_unselect(void) {
    spi_drain();
    SD_CS_HIGH();
    (void)spi_xfer(0xFF);       /* extra clocks so the card releases DO */
    spi_drain();
}

/* 0xFF means ready. Returns the last byte read. */
static uint8_t wait_not_busy(uint32_t ms) {
    const uint32_t t0 = cycles_now();
    uint8_t r;
    do {
        r = spi_xfer(0xFF);
        if (r == 0xFF) return r;
    } while (!timed_out(t0, ms));
    return r;
}

static uint8_t read_r1(uint32_t tries) {
    uint8_t r;
    do { r = spi_xfer(0xFF); } while ((r & R1_NOT_R1) && --tries);
    return r;
}

static uint8_t send_cmd(uint8_t cmd, uint32_t arg) {
    uint8_t buf[6], r1;

    if (cmd & 0x80) {                       /* ACMDxx: CMD55 first */
        r1 = send_cmd(CMD55, 0);
        if (r1 > 1) return r1;
    }
    if (wait_not_busy(500) != 0xFF) return 0xFF;

    buf[0] = cmd & 0x7F;
    buf[1] = (uint8_t)(arg >> 24);
    buf[2] = (uint8_t)(arg >> 16);
    buf[3] = (uint8_t)(arg >> 8);
    buf[4] = (uint8_t)arg;
    /* Only CMD0 and CMD8 are sent before CRC is switched off, so those two
     * need their real (constant) CRC; everything else takes the stop bit. */
    buf[5] = (cmd == CMD0) ? 0x95 : (cmd == CMD8) ? 0x87 : 0x01;
    spi_write(buf, 6);

    if (cmd == CMD12) (void)spi_xfer(0xFF);  /* stuff byte */

    r1 = read_r1(100);
    if (r1 & (R1_NOT_R1 | R1_CRC_ERROR | R1_ERASE_RESET | R1_ERR_ERASE)) return r1;
    return r1;
}

static bool rx_block(uint8_t *buf, uint32_t len) {
    const uint32_t t0 = cycles_now();
    uint8_t tok;
    do {
        tok = spi_xfer(0xFF);
        if (tok != 0xFF) break;
    } while (!timed_out(t0, 250));
    if (tok != TOKEN_START_BLOCK) return false;
    spi_read(buf, len);
    (void)spi_xfer(0xFF);        /* discard CRC16 */
    (void)spi_xfer(0xFF);
    return true;
}

static bool tx_block(const uint8_t *buf, uint32_t len) {
    if (wait_not_busy(250) != 0xFF) return false;
    (void)spi_xfer(TOKEN_START_BLOCK);
    spi_write(buf, len);
    (void)spi_xfer(0xFF);        /* dummy CRC16 */
    (void)spi_xfer(0xFF);
    if ((spi_xfer(0xFF) & 0x1F) != TOKEN_ACCEPTED) return false;
    return wait_not_busy(250) == 0xFF;
}

bool sd_init(void) {
    uint8_t type = 0;
    uint32_t cnt = 100;

    card_status = 0;
    LCD_CS_HIGH();
    SD_CS_HIGH();
    spi_set_speed(SPI_BR_DIV256);        /* 72 MHz / 256 = 281 kHz */
    for (int n = 0; n < 10; n++) (void)spi_xfer(0xFF);  /* 80 clocks, CS high */

    sd_select(SPI_BR_DIV256);
    if (send_cmd(CMD0, 0) == R1_IDLE) {
        if (send_cmd(CMD8, 0x1AAU) == R1_IDLE) {        /* SDC v2+ */
            uint8_t b[4];
            spi_read(b, 4);
            const uint32_t echo = ((uint32_t)b[0] << 24) | ((uint32_t)b[1] << 16)
                                | ((uint32_t)b[2] << 8) | b[3];
            if ((echo & 0xFFFU) == 0x1AAU) {            /* 2.7-3.6 V, pattern ok */
                while (send_cmd(ACMD41, OCR_CAPACITY) != 0 && --cnt) delay_ms(10);
                if (cnt && send_cmd(CMD58, 0) == 0) {
                    uint32_t ocr;
                    spi_read((uint8_t *)&ocr, 4);
                    type = (ocr & OCR_SWAP(OCR_CAPACITY)) ? (CT_SD2 | CT_BLOCK)
                                                          : CT_SD2;
                }
            }
        } else {                                        /* SDC v1 or MMC */
            const uint8_t c = (send_cmd(ACMD41, 0) <= 1) ? ACMD41 : CMD1;
            while (send_cmd(c, 0) && --cnt) delay_ms(10);
            if (cnt && send_cmd(CMD16, SD_SECTOR_SIZE) == 0)
                type = (c == ACMD41) ? CT_SD1 : CT_MMC;
        }
    }
    sd_unselect();
    if (type) card_status = CT_POWER | type;
    return card_status != 0;
}

bool sd_ready(void) { return card_status != 0; }

bool sd_read(uint32_t sector, uint8_t *buf, uint32_t count) {
    if (!(card_status & CT_POWER)) return false;
    if (!(card_status & CT_BLOCK)) sector *= SD_SECTOR_SIZE;  /* byte address */

    sd_select(SPI_BR_DIV2);
    bool ok = true;
    for (; count && ok; count--, sector += (card_status & CT_BLOCK) ? 1
                                                                    : SD_SECTOR_SIZE) {
        /* Single-block reads throughout: one CMD17 per sector costs a little
         * throughput but removes the CMD18/CMD12 abort path, which is where
         * SPI-mode multi-block goes wrong. Still ~0.3 s for a 144 KB image. */
        ok = (send_cmd(CMD17, sector) == 0) && rx_block(buf, SD_SECTOR_SIZE);
        buf += SD_SECTOR_SIZE;
    }
    sd_unselect();
    return ok;
}

bool sd_write(uint32_t sector, const uint8_t *buf, uint32_t count) {
    if (!(card_status & CT_POWER)) return false;
    if (!(card_status & CT_BLOCK)) sector *= SD_SECTOR_SIZE;

    sd_select(SPI_BR_DIV2);
    bool ok = true;
    for (; count && ok; count--, sector += (card_status & CT_BLOCK) ? 1
                                                                    : SD_SECTOR_SIZE) {
        ok = (send_cmd(CMD24, sector) == 0) && tx_block(buf, SD_SECTOR_SIZE);
        buf += SD_SECTOR_SIZE;
    }
    sd_unselect();
    return ok;
}
