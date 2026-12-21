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
