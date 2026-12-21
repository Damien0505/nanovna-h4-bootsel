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
/* Clock, GPIO, SPI1 and a cycle-counter time base for the boot selector.
 * Clock tree matches NANOVNA_STM32_F303/mcuconf.h: HSE 8 MHz, PREDIV 1,
 * PLLMUL 9 -> SYSCLK 72 MHz, AHB 72, APB1 36, APB2 72 (so SPI1 is 72 MHz). */
#include "board.h"
#include "hal.h"

void clock_init(void) {
    /* Two wait states are required above 48 MHz; set them with the prefetch
     * buffer before switching, never after. */
    FLASH->ACR = FLASH_ACR_PRFTBE | FLASH_ACR_LATENCY_1;

    RCC->CR |= RCC_CR_HSEON;
    while (!(RCC->CR & RCC_CR_HSERDY)) { }

    RCC->CFGR = RCC_CFGR_PLLSRC_HSE_PREDIV   /* PLL from HSE/PREDIV      */
              | RCC_CFGR_PLLMUL9             /* 8 MHz x 9  = 72 MHz      */
              | RCC_CFGR_HPRE_DIV1           /* AHB  = 72 MHz            */
              | RCC_CFGR_PPRE1_DIV2          /* APB1 = 36 MHz (max 36)   */
              | RCC_CFGR_PPRE2_DIV1;         /* APB2 = 72 MHz            */
    RCC->CFGR2 = RCC_CFGR2_PREDIV_DIV1;

    RCC->CR |= RCC_CR_PLLON;
    while (!(RCC->CR & RCC_CR_PLLRDY)) { }

    RCC->CFGR = (RCC->CFGR & ~RCC_CFGR_SW) | RCC_CFGR_SW_PLL;
    while ((RCC->CFGR & RCC_CFGR_SWS) != RCC_CFGR_SWS_PLL) { }
}

/* ---- time base: DWT cycle counter, 72 MHz, wraps every ~59 s ---- */
#define CYCLES_PER_US 72U

void delay_us(uint32_t us) {
    const uint32_t start = DWT->CYCCNT;
    const uint32_t ticks = us * CYCLES_PER_US;
    while ((uint32_t)(DWT->CYCCNT - start) < ticks) { }
}

void delay_ms(uint32_t ms) {
    while (ms--) delay_us(1000);
}

uint32_t now_us(void) {
    return DWT->CYCCNT / CYCLES_PER_US;
}

bool timed_out(uint32_t start_cycles, uint32_t ms) {
    return (uint32_t)(DWT->CYCCNT - start_cycles) > ms * 1000U * CYCLES_PER_US;
}

uint32_t cycles_now(void) { return DWT->CYCCNT; }

/* ---- GPIO ---- */
static void pin_mode(GPIO_TypeDef *p, uint32_t pin, uint32_t moder,
                     uint32_t pupd, uint32_t af) {
    p->MODER   = (p->MODER   & ~(3U  << (pin * 2)))  | (moder << (pin * 2));
    p->OSPEEDR = (p->OSPEEDR | (3U  << (pin * 2)));          /* high speed */
    p->PUPDR   = (p->PUPDR   & ~(3U  << (pin * 2)))  | (pupd  << (pin * 2));
    if (pin < 8) p->AFR[0] = (p->AFR[0] & ~(0xFU << (pin * 4))) | (af << (pin * 4));
    else         p->AFR[1] = (p->AFR[1] & ~(0xFU << ((pin - 8) * 4)))
                           | (af << ((pin - 8) * 4));
}

#define MODE_IN   0U
#define MODE_OUT  1U
#define MODE_AF   2U
#define MODE_ANA  3U
#define PUPD_NONE 0U
#define PUPD_UP   1U
#define PUPD_DOWN 2U

void gpio_init(void) {
    RCC->AHBENR |= RCC_AHBENR_GPIOAEN | RCC_AHBENR_GPIOBEN;

    /* Chip selects idle high before they are switched to outputs, so no
     * device sees a spurious select while the bus is being set up. */
    GPIO_SET(GPIOB, PIN_LCD_CS);
    GPIO_SET(GPIOB, PIN_SD_CS);
    GPIO_SET(GPIOA, PIN_LCD_RESET);

    pin_mode(GPIOB, PIN_LCD_CS,    MODE_OUT, PUPD_NONE, 0);
    pin_mode(GPIOB, PIN_LCD_CD,    MODE_OUT, PUPD_NONE, 0);
    pin_mode(GPIOB, PIN_SD_CS,     MODE_OUT, PUPD_UP,   0);
    pin_mode(GPIOA, PIN_LCD_RESET, MODE_OUT, PUPD_NONE, 0);

    pin_mode(GPIOB, PIN_SPI_SCLK,  MODE_AF,  PUPD_NONE, 5);  /* AF5 = SPI1 */
    pin_mode(GPIOB, PIN_SPI_MISO,  MODE_AF,  PUPD_UP,   5);
    pin_mode(GPIOB, PIN_SPI_MOSI,  MODE_AF,  PUPD_NONE, 5);

    /* The jog switch closes to VCC, not to ground: NanoVNA-D's board.h sets
     * PA0..PA3 pull-DOWN and btn_check() treats a HIGH bit as pressed.  With a
     * pull-up the lever lines sit high and stay high when closed, so they can
     * never register -- which is how it behaved on hardware. */
    pin_mode(GPIOA, PIN_BUTTON,    MODE_IN,  PUPD_DOWN, 0);
    pin_mode(GPIOA, PIN_LEVER1,    MODE_IN,  PUPD_DOWN, 0);
    pin_mode(GPIOA, PIN_PUSH,      MODE_IN,  PUPD_DOWN, 0);
    pin_mode(GPIOA, PIN_LEVER2,    MODE_IN,  PUPD_DOWN, 0);
}

/* ---- SPI1, master, 8-bit, mode 0 ---- */
/* The backlight is PA5 driven by DAC1 channel 2, not a GPIO.  Without this the
 * loader draws a perfectly good screen onto an unlit panel and looks dead --
 * which is exactly how it presented on hardware the first time.  The emulator
 * cannot catch it: it models the display controller, not the lamp. */
/* Just enough to read the jog switch, and nothing else.  Called on the fast
 * path before clock_init(), so it must not assume 72 MHz or any peripheral
 * beyond GPIOA -- which is available straight out of reset. */
void jog_input_init(void) {
    RCC->AHBENR |= RCC_AHBENR_GPIOAEN;
    pin_mode(GPIOA, PIN_BUTTON, MODE_IN, PUPD_DOWN, 0);
    pin_mode(GPIOA, PIN_LEVER1, MODE_IN, PUPD_DOWN, 0);
    pin_mode(GPIOA, PIN_PUSH,   MODE_IN, PUPD_DOWN, 0);
    pin_mode(GPIOA, PIN_LEVER2, MODE_IN, PUPD_DOWN, 0);
}

void backlight_init(void) {
    pin_mode(GPIOA, PIN_LCD_BL, MODE_ANA, PUPD_NONE, 0);
    RCC->APB1ENR |= RCC_APB1ENR_DAC1EN;
    DAC->CR      |= DAC_CR_EN2;
    DAC->DHR12R2  = BL_DAC_DEFAULT;
}

void spi_init(void) {
    RCC->APB2ENR |= RCC_APB2ENR_SPI1EN;
    RCC->APB2RSTR |=  RCC_APB2RSTR_SPI1RST;   /* known state: the I2S/SPI   */
    RCC->APB2RSTR &= ~RCC_APB2RSTR_SPI1RST;   /* stale-DR trap bites here   */

    BUS_SPI->CR1 = 0;
    BUS_SPI->CR2 = SPI_CR2_FRXTH               /* RXNE on 8 bits, not 16    */
                 | (7U << SPI_CR2_DS_Pos);     /* 8-bit frames              */
    BUS_SPI->CR1 = SPI_CR1_MSTR | SPI_CR1_SSM | SPI_CR1_SSI
                 | SPI_BR_DIV2 | SPI_CR1_SPE;
}

void spi_set_speed(uint32_t br) {
    BUS_SPI->CR1 = (BUS_SPI->CR1 & ~SPI_CR1_BR) | br;
}

uint8_t spi_xfer(uint8_t out) {
    while (!(BUS_SPI->SR & SPI_SR_TXE)) { }
    *(volatile uint8_t *)&BUS_SPI->DR = out;
    while (!(BUS_SPI->SR & SPI_SR_RXNE)) { }
    return *(volatile uint8_t *)&BUS_SPI->DR;
}

void spi_write(const uint8_t *p, uint32_t n) {
    while (n--) (void)spi_xfer(*p++);
}

void spi_read(uint8_t *p, uint32_t n) {
    while (n--) *p++ = spi_xfer(0xFF);
}

/* Drain the FIFOs and wait for the shift register, so the next chip select
 * does not pick up a leftover byte. This is the same hazard tinyPFA hit on
 * its I2S restart (a stale half-word still sitting in DR). */
void spi_drain(void) {
    while (BUS_SPI->SR & SPI_SR_BSY) { }
    while (BUS_SPI->SR & SPI_SR_RXNE) (void)*(volatile uint8_t *)&BUS_SPI->DR;
}
