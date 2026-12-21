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
#ifndef LCD_LOADER_H
#define LCD_LOADER_H
#include <stdint.h>

#define RGB565(r,g,b) ((uint16_t)(((r)&0xF8)<<8 | ((g)&0xFC)<<3 | ((b)&0xF8)>>3))
#define C_BLACK  RGB565(0,0,0)
#define C_WHITE  RGB565(255,255,255)
#define C_GREY   RGB565(128,128,128)
#define C_GREEN  RGB565(0,200,0)
#define C_RED    RGB565(230,40,40)
#define C_BLUE   RGB565(40,90,220)
#define C_YELLOW RGB565(240,200,0)

/* The font is 6x8; text is drawn at an integer scale. */
#define GLYPH_W 6
#define GLYPH_H 8

void lcd_init(void);
void lcd_fill(int x, int y, int w, int h, uint16_t c);
void lcd_clear(uint16_t c);
void lcd_text(int x, int y, const char *s, uint16_t fg, uint16_t bg, int scale);
void lcd_printf(int x, int y, uint16_t fg, uint16_t bg, int scale,
                const char *fmt, ...);
void lcd_progress(int x, int y, int w, int h, int pct, uint16_t fg, uint16_t bg);
#endif
