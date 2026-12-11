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
