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
 * The ST7796S init sequence is taken verbatim from NanoVNA-D's lcd.c,
 * so the panel comes up exactly as the application firmwares expect.
 * NanoVNA-D is Copyright (C) 2019-2024 Dmitry (DiSlord) and
 * 2016-2019 TAKAHASHI Tomohiro (TTRFTECH), GPL-3.0-or-later.
 */
/* ST7796S (480x320, SPI) text-only driver for the boot selector.
 * Init sequence taken verbatim from NanoVNA-D's lcd.c ST7796S_init_seq so the
 * panel comes up exactly as the application firmwares expect it. */
#include "board.h"
#include "hal.h"
#include "lcd.h"
#include <stdarg.h>

#define LCD_SWRESET   0x01
#define LCD_SLPOUT    0x11
#define LCD_DISPOFF   0x28
#define LCD_DISPON    0x29
#define LCD_CASET     0x2A
#define LCD_RASET     0x2B
#define LCD_RAMWR     0x2C
#define LCD_MADCTL    0x36
#define LCD_COLMOD    0x3A
#define LCD_WRDISBV   0x51

#define MADCTL_BGR    0x08
#define MADCTL_MV     0x20

#define IFMODE  0xB0
#define FRMCTR1 0xB1
#define DIC     0xB4
#define DFC     0xB6
#define EM      0xB7
#define PWR1    0xC0
#define PWR2    0xC1
#define VCMPCTL 0xC5

extern const uint8_t font5x7[];
#define FONT_FIRST 0x20
#define FONT_COUNT 96

#define CS_LOW()   GPIO_CLR(GPIOB, PIN_LCD_CS)
#define CS_HIGH()  GPIO_SET(GPIOB, PIN_LCD_CS)
#define CD_CMD()   GPIO_CLR(GPIOB, PIN_LCD_CD)
#define CD_DATA()  GPIO_SET(GPIOB, PIN_LCD_CD)

static const uint8_t init_seq[] = {
    LCD_SWRESET, 0,
    LCD_DISPOFF, 0,
    IFMODE,      1, 0x00,
    FRMCTR1,     1, 0x0A,
    DIC,         1, 0x02,
    DFC,         3, 0x02, 0x02, 0x3B,
    EM,          1, 0xC6,
    PWR1,        2, 0x17, 0x15,
    PWR2,        1, 0x41,
    VCMPCTL,     3, 0x00, 0x12, 0x80,
    LCD_MADCTL,  1, MADCTL_MV | MADCTL_BGR,   /* landscape, BGR */
    LCD_COLMOD,  1, 0x55,                     /* 16 bpp */
    LCD_WRDISBV, 1, 0xFF,
    LCD_SLPOUT,  0,
    LCD_DISPON,  0,
    0
};

static void cmd(uint8_t c, const uint8_t *data, int len) {
    spi_drain();
    CS_LOW();
    CD_CMD();
    (void)spi_xfer(c);
    if (len) { spi_drain(); CD_DATA(); spi_write(data, (uint32_t)len); }
    spi_drain();
    CS_HIGH();
}

static void set_window(int x, int y, int w, int h) {
    uint8_t b[4];
    const int x1 = x + w - 1, y1 = y + h - 1;
    b[0] = (uint8_t)(x >> 8);  b[1] = (uint8_t)x;
    b[2] = (uint8_t)(x1 >> 8); b[3] = (uint8_t)x1;
    cmd(LCD_CASET, b, 4);
    b[0] = (uint8_t)(y >> 8);  b[1] = (uint8_t)y;
    b[2] = (uint8_t)(y1 >> 8); b[3] = (uint8_t)y1;
    cmd(LCD_RASET, b, 4);
}

/* Open a RAMWR stream; caller pushes pixels then calls lcd_end(). Streaming
 * avoids needing a framebuffer, which there is no RAM for. */
static void lcd_begin(int x, int y, int w, int h) {
    set_window(x, y, w, h);
    spi_drain();
    CS_LOW();
    CD_CMD();
    (void)spi_xfer(LCD_RAMWR);
    spi_drain();
    CD_DATA();
}

static inline void push(uint16_t c) {
    (void)spi_xfer((uint8_t)(c >> 8));
    (void)spi_xfer((uint8_t)c);
}

static void lcd_end(void) { spi_drain(); CS_HIGH(); }

void lcd_init(void) {
    spi_set_speed(SPI_BR_DIV2);          /* 36 MHz: the panel is happy here */
    GPIO_CLR(GPIOA, PIN_LCD_RESET);
    delay_ms(5);
    GPIO_SET(GPIOA, PIN_LCD_RESET);
    delay_ms(5);
    for (const uint8_t *p = init_seq; *p; ) {
        const uint8_t c = *p++, n = *p++;
        cmd(c, p, n);
        p += n;
        if (c == LCD_SWRESET || c == LCD_SLPOUT) delay_ms(130);
    }
}

void lcd_fill(int x, int y, int w, int h, uint16_t c) {
    if (w <= 0 || h <= 0) return;
    lcd_begin(x, y, w, h);
    for (uint32_t n = (uint32_t)w * (uint32_t)h; n; n--) push(c);
    lcd_end();
}

void lcd_clear(uint16_t c) { lcd_fill(0, 0, LCD_W, LCD_H, c); }

void lcd_text(int x, int y, const char *s, uint16_t fg, uint16_t bg, int scale) {
    if (scale < 1) scale = 1;
    for (; *s; s++) {
        unsigned ch = (unsigned char)*s;
        if (ch < FONT_FIRST || ch >= FONT_FIRST + FONT_COUNT) ch = '?';
        const uint8_t *g = &font5x7[(ch - FONT_FIRST) * 5];
        lcd_begin(x, y, GLYPH_W * scale, GLYPH_H * scale);
        /* Column-major font, row-major panel: walk rows outermost. */
        for (int row = 0; row < GLYPH_H; row++)
            for (int ry = 0; ry < scale; ry++)
                for (int col = 0; col < GLYPH_W; col++) {
                    const int on = (col < 5) && (g[col] >> row) & 1;
                    for (int rx = 0; rx < scale; rx++) push(on ? fg : bg);
                }
        lcd_end();
        x += GLYPH_W * scale;
        if (x + GLYPH_W * scale > LCD_W) return;
    }
}

/* ---- the smallest formatter that covers what the loader prints ---- */
static char *utoa_rev(char *p, uint32_t v, unsigned base, int width, char pad) {
    char tmp[12];
    int n = 0;
    do { tmp[n++] = "0123456789ABCDEF"[v % base]; v /= base; } while (v);
    while (n < width) tmp[n++] = pad;
    while (n) *p++ = tmp[--n];
    return p;
}

void lcd_printf(int x, int y, uint16_t fg, uint16_t bg, int scale,
                const char *fmt, ...) {
    char buf[80], *p = buf;
    const char *const end = buf + sizeof buf - 1;
    va_list ap;
    va_start(ap, fmt);
    for (; *fmt && p < end; fmt++) {
        if (*fmt != '%') { *p++ = *fmt; continue; }
        fmt++;
        int width = 0;
        char pad = ' ';
        if (*fmt == '0') { pad = '0'; fmt++; }
        while (*fmt >= '0' && *fmt <= '9') width = width * 10 + (*fmt++ - '0');
        switch (*fmt) {
        case 'u': p = utoa_rev(p, va_arg(ap, uint32_t), 10, width, pad); break;
        case 'x': case 'X':
                  p = utoa_rev(p, va_arg(ap, uint32_t), 16, width, pad); break;
        case 'd': {
            int32_t v = va_arg(ap, int32_t);
            if (v < 0) { *p++ = '-'; v = -v; }
            p = utoa_rev(p, (uint32_t)v, 10, width, pad);
            break;
        }
        case 's': {
            const char *s = va_arg(ap, const char *);
            while (*s && p < end) *p++ = *s++;
            break;
        }
        case '%': *p++ = '%'; break;
        default: *p++ = '?'; break;
        }
    }
    va_end(ap);
    *p = 0;
    lcd_text(x, y, buf, fg, bg, scale);
}

void lcd_progress(int x, int y, int w, int h, int pct, uint16_t fg, uint16_t bg) {
    if (pct < 0) pct = 0;
    if (pct > 100) pct = 100;
    const int fill = (w - 2) * pct / 100;
    lcd_fill(x, y, w, 1, fg);
    lcd_fill(x, y + h - 1, w, 1, fg);
    lcd_fill(x, y, 1, h, fg);
    lcd_fill(x + w - 1, y, 1, h, fg);
    lcd_fill(x + 1, y + 1, fill, h - 2, fg);
    lcd_fill(x + 1 + fill, y + 1, w - 2 - fill, h - 2, bg);
}
