#ifndef SD_LOADER_H
#define SD_LOADER_H
#include <stdint.h>
#include <stdbool.h>
#define SD_SECTOR_SIZE 512
bool sd_init(void);
bool sd_ready(void);
bool sd_read(uint32_t sector, uint8_t *buf, uint32_t count);
bool sd_write(uint32_t sector, const uint8_t *buf, uint32_t count);
#endif
