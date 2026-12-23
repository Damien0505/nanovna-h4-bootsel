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
/* NanoVNA-H4 boot selector.
 *
 * Firmware images live on the microSD card as .BIN files linked to run at
 * 0x08004000 (see bootsel/tools/relink.sh). /FIRMWARE/INDEX.TXT names them and
 * records where each one keeps its settings, because the three firmwares do not
 * agree on that: NanoVNA-D and tinyPFA use 0x08023800, DipStick 0x0802D800.
 *
 * Normal boot does not touch the card: the state page records what is in the
 * app slot, and if its CRC32 still matches we jump straight in. Only an actual
 * change of firmware costs a reflash.
 */
#include "board.h"
#include "hal.h"
#include "lcd.h"
#include "sd.h"
#include "flashprog.h"
#include "ff.h"

#define STATE_MAGIC   0x53425645U   /* "EVBS" little-endian: boot-selector  */
/* 2: state_t gained file[], so the .SET backup is named after the image file
 * instead of the menu name. A version-1 page is simply not valid, which means
 * the menu on the next boot and one more firmware write -- no data is at risk. */
#define STATE_VERSION 2U
#define MAX_ENTRIES   8
#define NAME_LEN      20
#define FILE_LEN      13            /* 8.3 + NUL                           */

typedef struct {
    uint32_t magic, version;
    char     name[NAME_LEN];
    char     file[FILE_LEN];       /* names the .SET backup -- see path_for() */
    uint32_t image_len, image_crc;
    uint32_t set_start, set_len;
    uint32_t crc;                   /* over everything above               */
} state_t;

#define VER_LEN 12

typedef struct {
    char     name[NAME_LEN];
    char     file[FILE_LEN];
    uint32_t set_start, set_len;
    char     version[VER_LEN];   /* optional 5th index field; "" if absent */
} entry_t;

/* Transient buffers in CCM so they cost no main RAM (FatFs needs that). */
static __attribute__((section(".ccm"))) uint8_t  buf[4096];
static __attribute__((section(".ccm"))) entry_t  entries[MAX_ENTRIES];
static FATFS fs;
static FIL   fil;

/* ------------------------------------------------------------------ utils */

static int streq(const char *a, const char *b) {
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

static int slen(const char *s) {
    int n = 0;
    while (s[n]) n++;
    return n;
}

static void strcopy(char *d, const char *s, int n) {
    int i = 0;
    for (; s[i] && i < n - 1; i++) d[i] = s[i];
    d[i] = 0;
}

static uint32_t parse_u32(const char *s, const char **endp) {
    uint32_t v = 0;
    while (*s == ' ' || *s == '\t') s++;
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {
        s += 2;
        for (;; s++) {
            const char c = *s;
            uint32_t d;
            if      (c >= '0' && c <= '9') d = (uint32_t)(c - '0');
            else if (c >= 'a' && c <= 'f') d = (uint32_t)(c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') d = (uint32_t)(c - 'A' + 10);
            else break;
            v = v * 16 + d;
        }
    } else {
        while (*s >= '0' && *s <= '9') v = v * 10 + (uint32_t)(*s++ - '0');
    }
    if (endp) *endp = s;
    return v;
}

/* --------------------------------------------------------------- UI bits */

/* Layout for the 480x320 panel. The first cut put everything in the top-left
 * third and left half the screen empty, which looks unfinished on a 4" display
 * held in the hand. Text is big enough to read at arm's length. */
/* Bump this, CHANGELOG.md and the git tag together -- see CONTRIBUTING.md.
 * It is drawn on every loader screen on purpose: a bug report that says
 * "the menu looked like this" is worth little without knowing which loader
 * drew it, and the loader is the one component a user cannot query over USB. */
#define BOOTSEL_VERSION "v0.1.1-alpha"

#define MARGIN      14
#define TITLE_Y     14
#define TITLE_SCALE 3
#define VER_SCALE   2
#define RULE_Y      52
#define BODY_Y      78
#define FOOTER_Y    296

/* Menu rows: three entries get the big treatment, more and it has to shrink
 * to fit 320 px. */
#define ROW_SCALE(n)  ((n) <= 4 ? 3 : 2)
#define ROW_PITCH(n)  ((n) <= 4 ? 48 : 30)
#define ROW_H(n)      ((n) <= 4 ? 38 : 24)
#define ROW_Y(n, i)   (BODY_Y + (i) * ROW_PITCH(n))

static void screen(const char *title) {
    lcd_clear(C_BLACK);
    lcd_text(MARGIN, TITLE_Y, title, C_YELLOW, C_BLACK, TITLE_SCALE);

    /* Right-aligned from the string's own length, so bumping the version
     * cannot silently push it off the panel or into the title. */
    int n = 0;
    for (const char *v = BOOTSEL_VERSION; *v; v++) n++;
    const int w = n * GLYPH_W * VER_SCALE;
    lcd_text(LCD_W - MARGIN - w, TITLE_Y + 4, BOOTSEL_VERSION,
             C_GREY, C_BLACK, VER_SCALE);

    lcd_fill(0, RULE_Y, LCD_W, 2, C_GREY);
}

static void footer(const char *s) {
    lcd_text(MARGIN, FOOTER_Y, s, C_GREY, C_BLACK, 2);
}

static void die(const char *msg) {
    screen("BOOT SELECTOR");
    lcd_text(MARGIN, BODY_Y, msg, C_RED, C_BLACK, 3);
    lcd_text(MARGIN, BODY_Y + 70,
             "BOOT0 to Vdd at power-on reaches the", C_WHITE, C_BLACK, 2);
    lcd_text(MARGIN, BODY_Y + 94,
             "ROM DFU bootloader. It cannot be",     C_WHITE, C_BLACK, 2);
    lcd_text(MARGIN, BODY_Y + 118,
             "erased: a USB reflash always works.",  C_WHITE, C_BLACK, 2);
    footer("halted");
    for (;;) { }
}

/* The jog switch: LEVER1/LEVER2 either side, PUSH to confirm. Active low. */
/* Active HIGH: the switch closes to VCC and the pins are pulled down.  See
 * the note in hal.c gpio_init(). */
#define JOG_UP()    (GPIO_GET(GPIOA, PIN_LEVER1))
#define JOG_DOWN()  (GPIO_GET(GPIOA, PIN_LEVER2))
#define JOG_PUSH()  (GPIO_GET(GPIOA, PIN_PUSH))

/* Only the levers open the menu.  The centre press is reserved for DFU and is
 * handled in enter_rom_dfu_if_held(), before the clock is even touched. */
static bool held_at_boot(void) {
    for (int i = 0; i < 20; i++) {
        if (JOG_UP() || JOG_DOWN()) return true;
        delay_ms(1);
    }
    return false;
}

/* Bounded on purpose.  If a line ever reads stuck-pressed -- a wrong pull
 * setting, a shorted switch, a damaged pad -- an unbounded wait here wedges
 * the loader with the menu on screen and no way out but DFU.  Two seconds is
 * far longer than any human press, so giving up costs a real user nothing. */
static void wait_release(void) {
    for (int ms = 0; ms < 2000; ms += 5) {
        if (!(JOG_PUSH() || JOG_UP() || JOG_DOWN())) break;
        delay_ms(5);
    }
    delay_ms(30);
}

/* ------------------------------------------------------- state page */

static const state_t *live_state(void) {
    return (const state_t *)STATE_PAGE_ADDR;
}

static bool state_valid(const state_t *s) {
    if (s->magic != STATE_MAGIC || s->version != STATE_VERSION) return false;
    return crc32_mem(s, sizeof(*s) - sizeof(uint32_t)) == s->crc;
}

static bool write_state(const entry_t *e, uint32_t len, uint32_t crc) {
    state_t s = {0};
    s.magic     = STATE_MAGIC;
    s.version   = STATE_VERSION;
    strcopy(s.name, e->name, NAME_LEN);
    strcopy(s.file, e->file, FILE_LEN);
    s.image_len = len;
    s.image_crc = crc;
    s.set_start = e->set_start;
    s.set_len   = e->set_len;
    s.crc       = crc32_mem(&s, sizeof(s) - sizeof(uint32_t));

    if (flash_erase_range(STATE_PAGE_ADDR, FLASH_PAGE_SIZE)) return false;
    return flash_program(STATE_PAGE_ADDR, &s, sizeof(s)) == FLASH_OK;
}

/* ------------------------------------------------------- jump to app */

__attribute__((noreturn))
/* The handover, and deliberately almost nothing.
 *
 * This is only ever reached from the fast path, which runs before
 * clock_init(), so the chip is still as reset left it: HSI, PLL off, no
 * peripheral enabled, interrupts enabled.  That is precisely the state the
 * 44-byte trampoline hands over in, and the applications' __early_init calls
 * ChibiOS stm32_clock_init(), which configures HSE and the PLL from scratch
 * and expects to find them untouched.
 *
 * There used to be forty lines of teardown here -- SPI reset, GPIO and AFR
 * back to reset values, peripheral clocks cleared, the clock tree wound back
 * to HSI, flash latency restored, the cycle counter stopped.  All of it
 * existed to undo work this function no longer does.  Relinked tinyPFA
 * booted from the trampoline on battery and came up dark from that teardown,
 * same image and same cell, and the fix was to stop needing it. */
static void jump_to_app(void) {
    const uint32_t *v = (const uint32_t *)APP_BASE_ADDR;
    const uint32_t msp = v[0], entry = v[1];

    SCB->VTOR = APP_BASE_ADDR;
    __DSB();
    __ISB();

    __set_MSP(msp);
    ((void (*)(void))entry)();
    for (;;) { }
}

/* --------------------------------------------------- index file parsing */

static int read_index(void) {
    if (f_open(&fil, "/FIRMWARE/INDEX.TXT", FA_READ) != FR_OK) return -1;

    UINT got = 0;
    if (f_read(&fil, buf, sizeof(buf) - 1, &got) != FR_OK) { f_close(&fil); return -1; }
    f_close(&fil);
    buf[got] = 0;

    int n = 0;
    char *p = (char *)buf;
    while (*p && n < MAX_ENTRIES) {
        char *line = p;
        while (*p && *p != '\n') p++;
        if (*p) *p++ = 0;

        /* strip CR and leading space, skip blanks and comments */
        char *e = line;
        while (*e) e++;
        if (e > line && e[-1] == '\r') e[-1] = 0;
        while (*line == ' ' || *line == '\t') line++;
        if (*line == 0 || *line == '#') continue;

        /* name | file | set_start | set_len */
        char *f1 = line;
        char *bar = f1; while (*bar && *bar != '|') bar++;
        if (!*bar) continue;
        *bar = 0;
        char *f2 = bar + 1;
        bar = f2; while (*bar && *bar != '|') bar++;
        if (!*bar) continue;
        *bar = 0;
        const char *rest = bar + 1;

        /* trim trailing blanks on the two text fields */
        for (char *t = f1; *t; t++) if (*t == ' ' || *t == '\t') { *t = 0; break; }
        while (*f2 == ' ' || *f2 == '\t') f2++;
        for (char *t = f2; *t; t++) if (*t == ' ' || *t == '\t') { *t = 0; break; }

        entries[n].set_start = parse_u32(rest, &rest);
        while (*rest == ' ' || *rest == '\t' || *rest == '|') rest++;
        entries[n].set_len = parse_u32(rest, &rest);

        /* Optional 5th field: a version label. It is declared here rather
         * than read out of the image because scanning the .BIN is both slow
         * (the string sits 62-84% in, so most of 90-144 KB must be read
         * before the menu can draw) and wrong for two of the three: tinyPFA
         * builds with VERSION undefined, and DipStick reports the NanoVNA-D
         * base version rather than its own. */
        entries[n].version[0] = 0;
        while (*rest == ' ' || *rest == '\t') rest++;
        if (*rest == '|') {
            rest++;
            while (*rest == ' ' || *rest == '\t') rest++;
            int vi = 0;
            while (rest[vi] && rest[vi] != ' ' && rest[vi] != '\t'
                   && rest[vi] != '\r' && vi < VER_LEN - 1) {
                entries[n].version[vi] = rest[vi];
                vi++;
            }
            entries[n].version[vi] = 0;
        }
        if (entries[n].set_start < APP_BASE_ADDR ||
            entries[n].set_start + entries[n].set_len > FLASH_END_ADDR)
            continue;                        /* refuse to trust a bad line */
        strcopy(entries[n].name, f1, NAME_LEN);
        strcopy(entries[n].file, f2, FILE_LEN);
        n++;
    }
    return n;
}

/* ------------------------------------------- settings save and restore */

/* Name a side file after the image file, not after the menu name.  The menu
 * name is up to 19 characters of free text and was truncated to 8 here, so
 * "NanoVNA-D" and "NanoVNA-X" both became NanoVNA-.SET and shared one
 * settings backup: whichever was left last won, and the other was restored
 * from a file belonging to a different firmware.  The image file name comes
 * from the index, is already 8.3, and is what the card itself keys on, so
 * two entries collide here only when they name the same image -- in which
 * case they are the same firmware and sharing the file is right.
 * The extension is dropped: FILE.BIN -> /FIRMWARE/FILE.SET. */
static void path_for(char *out, const char *file, const char *ext) {
    char *p = out;
    for (const char *s = "/FIRMWARE/"; *s; s++) *p++ = *s;
    int i = 0;
    for (; file[i] && file[i] != '.' && i < 8; i++) {
        char c = file[i];
        if (c == ' ' || c == '/' || c == '\\') c = '_';
        *p++ = c;
    }
    if (i == 0) { *p++ = '_'; }      /* a nameless index entry still gets a path */
    for (const char *s = ext; *s; s++) *p++ = *s;
    *p = 0;
}

static bool save_settings(const state_t *s) {
    if (!s->set_len) return true;
    char path[32];
    path_for(path, s->file, ".SET");
    if (f_open(&fil, path, FA_WRITE | FA_CREATE_ALWAYS) != FR_OK) return false;

    bool ok = true;
    for (uint32_t off = 0; off < s->set_len && ok; off += sizeof(buf)) {
        uint32_t n = s->set_len - off;
        if (n > sizeof(buf)) n = sizeof(buf);
        const uint8_t *src = (const uint8_t *)(s->set_start + off);
        for (uint32_t i = 0; i < n; i++) buf[i] = src[i];
        UINT wrote = 0;
        ok = (f_write(&fil, buf, n, &wrote) == FR_OK) && wrote == n;
    }
    f_close(&fil);
    return ok;
}

static bool restore_settings(const entry_t *e) {
    if (!e->set_len) return true;
    char path[32];
    path_for(path, e->file, ".SET");
    if (f_open(&fil, path, FA_READ) != FR_OK) return true;   /* none yet: fine */

    bool ok = true;
    for (uint32_t off = 0; off < e->set_len && ok; off += sizeof(buf)) {
        uint32_t n = e->set_len - off;
        if (n > sizeof(buf)) n = sizeof(buf);
        UINT got = 0;
        if (f_read(&fil, buf, n, &got) != FR_OK || got == 0) break;

        /* The region was just erased, so a chunk that is all 0xFF is already
         * correct. Most of a cal area is blank, and skipping it is the
         * difference between ~5 s and well under one. */
        bool blank = true;
        for (UINT i = 0; i < got; i++) if (buf[i] != 0xFF) { blank = false; break; }
        if (!blank) ok = flash_program(e->set_start + off, buf, got) == FLASH_OK;
        if (got < n) break;
    }
    f_close(&fil);
    return ok;
}

/* ------------------------------------------------------------- flashing */

static bool flash_image(const entry_t *e, uint32_t *out_len, uint32_t *out_crc) {
    /* path_for() exists for the .SET names, which must be squeezed into 8.3;
     * the image file name came from the index already complete. */
    char path[32], *p = path;
    for (const char *s = "/FIRMWARE/"; *s; s++) *p++ = *s;
    for (const char *s = e->file; *s; s++) *p++ = *s;
    *p = 0;
    if (f_open(&fil, path, FA_READ) != FR_OK) return false;

    const uint32_t len = (uint32_t)f_size(&fil);
    if (len == 0 || APP_BASE_ADDR + len > e->set_start) { f_close(&fil); return false; }

    screen("WRITING FIRMWARE");
    lcd_text(MARGIN, BODY_Y, e->name, C_WHITE, C_BLACK, 3);
    lcd_printf(MARGIN, BODY_Y + 40, C_GREY, C_BLACK, 2,
               "%u bytes from %s", len, e->file);

    /* Erase everything above the loader. Leftover code from a larger previous
     * firmware would otherwise sit where the next one keeps its settings. */
    lcd_text(MARGIN, BODY_Y + 80, "erasing ", C_YELLOW, C_BLACK, 2);
    if (flash_erase_range(APP_BASE_ADDR, FLASH_END_ADDR - APP_BASE_ADDR)) {
        f_close(&fil);
        return false;
    }

    uint32_t crc = 0xFFFFFFFFU, done = 0;
    bool ok = true;
    lcd_text(MARGIN, BODY_Y + 80, "writing ", C_YELLOW, C_BLACK, 2);
    while (done < len && ok) {
        UINT got = 0;
        if (f_read(&fil, buf, sizeof(buf), &got) != FR_OK || got == 0) { ok = false; break; }
        ok = flash_program(APP_BASE_ADDR + done, buf, got) == FLASH_OK;
        crc = crc32_update(crc, buf, got);
        done += got;
        lcd_progress(MARGIN, BODY_Y + 118, LCD_W - 2 * MARGIN, 28,
                     (int)(done * 100 / len), C_GREEN, C_BLACK);
    }
    f_close(&fil);
    if (!ok) return false;

    *out_len = len;
    *out_crc = crc ^ 0xFFFFFFFFU;

    /* Read the slot back and compare: programming reported success per
     * half-word, but this also catches a bad read off the card. */
    if (crc32_mem((const void *)APP_BASE_ADDR, len) != *out_crc) return false;
    return true;
}

/* ---------------------------------------------------------------- menu */

static int menu(int count, const char *live_name) {
    int sel = 0;
    for (int i = 0; i < count; i++)
        if (streq(entries[i].name, live_name)) sel = i;

    int shown = -1;
    /* Seeded pressed: see the edge-detect note below. */
    bool prev_up = true, prev_dn = true, prev_pu = true;
    for (;;) {
        if (shown != sel) {
            const int sc = ROW_SCALE(count), h = ROW_H(count);
            screen("SELECT FIRMWARE");
            for (int i = 0; i < count; i++) {
                const bool cur = (i == sel);
                const bool live = streq(entries[i].name, live_name);
                const int y = ROW_Y(count, i);
                const uint16_t bg = cur ? C_GREEN : C_BLACK;
                /* Fill the whole row first so the highlight is a bar across
                 * the screen rather than a box crimped around the text. */
                lcd_fill(MARGIN - 6, y - 5, LCD_W - 2 * (MARGIN - 6), h, bg);
                lcd_text(MARGIN + 10, y, entries[i].name,
                         cur ? C_BLACK : C_WHITE, bg, sc);
                /* Version right-aligned, so names of different lengths do
                 * not push it around. */
                if (entries[i].version[0]) {
                    const int w = slen(entries[i].version) * GLYPH_W * 2;
                    lcd_text(LCD_W - MARGIN - 10 - w, y + (sc > 2 ? 4 : 0),
                             entries[i].version,
                             cur ? C_BLACK : C_GREY, bg, 2);
                }
                /* The right-hand side is taken, so "installed" is an accent
                 * bar down the left edge instead of a word. */
                /* Always yellow: on the green highlight a black bar is
                 * invisible, and the legend promises yellow. */
                if (live)
                    lcd_fill(MARGIN - 6, y - 5, 6, h, C_YELLOW);
            }
            lcd_text(MARGIN, FOOTER_Y - 26, "yellow bar = already installed",
                     C_YELLOW, C_BLACK, 2);
            footer("jog to move, press to boot");
            shown = sel;
        }
        /* Act on the press edge, not the level.  held_at_boot() accepts the
         * centre press as "show me the menu", so on entry that same press is
         * still down; on a level test the first loop immediately read it as
         * "select" and booted the installed firmware after one frame of menu.
         * Seeding every previous state as pressed means anything still held
         * from the boot gesture must be released before it counts. */
        const bool up = JOG_UP(), dn = JOG_DOWN(), pu = JOG_PUSH();
        if (up && !prev_up) { if (sel > 0) sel--; }
        if (dn && !prev_dn) { if (sel < count - 1) sel++; }
        if (pu && !prev_pu) { wait_release(); return sel; }
        prev_up = up; prev_dn = dn; prev_pu = pu;
        delay_ms(10);
    }
}

/* ---------------------------------------------------------------- main */

/* STM32F303xC system memory.  Confirmed on this board by reading the ROM
 * vector table over the firmware's shell: MSP 0x20001258, entry 0x1FFFF1BD. */
#define SYSMEM_BASE 0x1FFFD800U

/* Centre press at power-on hands the board to the ROM bootloader, giving the
 * loader a DFU escape hatch of its own -- without it, a broken loader can only
 * be recovered through the BOOT0 pads.
 *
 * This runs FIRST, before clock_init(), and that is the whole point: the chip
 * is still on HSI with the PLL off, no USB, and no peripheral enabled, which
 * is the state the ROM expects to start from.  Jumping later means undoing a
 * configured 72 MHz system with a live USB peripheral, which is exactly what
 * makes the applications' own "reset dfu" unreliable on this part.
 *
 * Interrupts are deliberately left enabled: the ROM services USB from them. */
static void enter_rom_dfu_if_held(void) {
    RCC->AHBENR |= RCC_AHBENR_GPIOAEN;
    GPIOA->MODER &= ~(3U << (PIN_PUSH * 2));                  /* input      */
    GPIOA->PUPDR  = (GPIOA->PUPDR & ~(3U << (PIN_PUSH * 2)))
                  | (2U << (PIN_PUSH * 2));                   /* pull-down  */

    /* Let the pull settle.  A plain loop, because the cycle counter is not
     * running yet and the core is on HSI, not the 72 MHz delay_ms assumes. */
    for (volatile uint32_t i = 0; i < 20000; i++) { }

    if (!GPIO_GET(GPIOA, PIN_PUSH)) return;

    RCC->APB2ENR |= RCC_APB2ENR_SYSCFGEN;
    SYSCFG->CFGR1 = (SYSCFG->CFGR1 & ~SYSCFG_CFGR1_MEM_MODE) | 1U;

    const uint32_t *v = (const uint32_t *)SYSMEM_BASE;
    SCB->VTOR = SYSMEM_BASE;
    __DSB();
    __ISB();
    __set_MSP(v[0]);
    ((void (*)(void))v[1])();
    for (;;) { }
}

void loader_main(void) {
    enter_rom_dfu_if_held();

    /* The fast path runs here, BEFORE clock_init(), so the application is
     * entered from a chip still in its reset state: HSI, no PLL, no
     * peripheral enabled, nothing to undo.  That is exactly the handover the
     * 44-byte trampoline performs, and the trampoline is the only handover
     * proven on hardware for all three firmwares.
     *
     * Found the hard way: the old order configured HSE, the PLL, SPI and the
     * GPIOs first and then tried to wind all of it back in jump_to_app().
     * Relinked tinyPFA booted from the trampoline on battery but came up dark
     * from the loader -- same image, same slot, same cell.  Rather than hunt
     * for which register in the teardown mattered, there is now no teardown:
     * the fast path never configures anything in the first place.
     *
     * It needs only flash reads for the CRC and GPIOA for the levers, both of
     * which work at reset.  The CRC costs longer at 8 MHz than at 72, but it
     * is a one-off ~150 ms and it buys a handover that cannot drift from the
     * one that is known to work. */
    jog_input_init();

    const state_t *st = live_state();
    const bool have_state = state_valid(st);
    const bool forced = held_at_boot();

    if (have_state && !forced &&
        crc32_mem((const void *)APP_BASE_ADDR, st->image_len) == st->image_crc) {
        jump_to_app();
    }

    clock_init();
    gpio_init();
    spi_init();

    /* Only the menu path lights the panel.  It cannot be handed to an
     * application in any case: ChibiOS hal_lld_init() does
     * rccResetAPB1(0xFFFFFFFF), which resets DAC1 and drops the lamp before
     * the application's own ui_init() sets it. */
    backlight_init();
    lcd_init();
    screen("BOOT SELECTOR");
    lcd_text(MARGIN, BODY_Y, "reading card", C_WHITE, C_BLACK, 3);

    if (!sd_init())                       die("no SD card");
    if (f_mount(&fs, "", 1) != FR_OK)     die("card not readable");
    const int n = read_index();
    if (n <= 0)                           die("no /FIRMWARE/INDEX.TXT");

    char live[NAME_LEN];
    strcopy(live, have_state ? st->name : "", NAME_LEN);

    const int sel = menu(n, live);
    const entry_t *e = &entries[sel];

    /* Chose what is already installed and it verifies: just boot it. */
    if (have_state && streq(e->name, live) &&
        crc32_mem((const void *)APP_BASE_ADDR, st->image_len) == st->image_crc) {
        jump_to_app();
    }

    if (have_state) {
        screen("SAVING SETTINGS");
        lcd_text(MARGIN, BODY_Y, st->name, C_WHITE, C_BLACK, 3);
        footer("keeping this firmware's calibration on the card");
        if (!save_settings(st)) die("could not save settings");
    }

    uint32_t len = 0, crc = 0;
    if (!flash_image(e, &len, &crc)) die("firmware write failed");

    screen("RESTORING SETTINGS");
    lcd_text(MARGIN, BODY_Y, e->name, C_WHITE, C_BLACK, 3);
    footer("putting its calibration back");
    if (!restore_settings(e)) die("could not restore settings");

    if (!write_state(e, len, crc)) die("could not write state page");

    screen("STARTING");
    lcd_text(MARGIN, BODY_Y, e->name, C_GREEN, C_BLACK, 3);
    delay_ms(400);

    /* Reset rather than jump.  The state page is written, so the fast path
     * above will enter the application on the way back up -- from reset
     * state, through the one handover that is known good.  This is what keeps
     * the menu path and the fast path from being two different handovers, one
     * of which gets far less testing. */
    NVIC_SystemReset();
    for (;;) { }
}
