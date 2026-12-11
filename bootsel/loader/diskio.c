/* FatFs disk bindings for the boot selector: straight through to sd.c. */
#include "ff.h"
#include "diskio.h"
#include "sd.h"

DSTATUS disk_initialize(BYTE pdrv) {
    if (pdrv) return STA_NOINIT;
    return sd_init() ? 0 : STA_NOINIT;
}

DSTATUS disk_status(BYTE pdrv) {
    if (pdrv) return STA_NOINIT;
    return sd_ready() ? 0 : STA_NOINIT;
}

DRESULT disk_read(BYTE pdrv, BYTE *buff, LBA_t sector, UINT count) {
    if (pdrv) return RES_PARERR;
    return sd_read((uint32_t)sector, buff, count) ? RES_OK : RES_ERROR;
}

#if FF_FS_READONLY == 0
DRESULT disk_write(BYTE pdrv, const BYTE *buff, LBA_t sector, UINT count) {
    if (pdrv) return RES_PARERR;
    return sd_write((uint32_t)sector, buff, count) ? RES_OK : RES_ERROR;
}
#endif

DRESULT disk_ioctl(BYTE pdrv, BYTE cmd, void *buff) {
    (void)buff;
    if (pdrv) return RES_PARERR;
    switch (cmd) {
    case CTRL_SYNC:        return RES_OK;
    case GET_SECTOR_SIZE:  *(WORD *)buff = SD_SECTOR_SIZE; return RES_OK;
    case GET_BLOCK_SIZE:   *(DWORD *)buff = 1; return RES_OK;
    default:               return RES_PARERR;
    }
}
