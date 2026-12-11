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
