# NanoVNA-H4 boot selector. Builds a bare-metal image for the first 16 KB of
# flash: no ChibiOS, no interrupts. FatFs and the CMSIS headers are taken from
# the NanoVNA-D tree so there is one copy of each.
PROJECT  = bootsel
REF      = ../../ref-nanovna-d
CHIBIOS  = $(REF)/ChibiOS
# Local FatFs copy with the loader's own ffconf.h -- see fatfs/ff.h.
FATFS    = fatfs

TRGT     = arm-none-eabi-
CC       = $(TRGT)gcc
LD       = $(TRGT)gcc
CP       = $(TRGT)objcopy
SZ       = $(TRGT)size
OD       = $(TRGT)objdump

BUILD    = build

CSRC     = startup.c hal.c lcd.c font6x8.c sd.c flashprog.c diskio.c main.c \
           $(FATFS)/ff.c $(FATFS)/ffsystem.c

INCDIR   = . $(FATFS) \
           $(CHIBIOS)/os/common/ext/CMSIS/include \
           $(CHIBIOS)/os/common/ext/CMSIS/ST/STM32F3xx

DEFS     = -DSTM32F303xC

# -Os throughout: this has to fit in 14 KB and nothing here is hot.
# -ffreestanding because there is no libc startup, and --specs=nosys for the
# few stubs the linker still wants.
OPT      = -Os -ffreestanding -fno-common -ffunction-sections -fdata-sections \
           -fno-builtin-printf -std=c11
WARN     = -Wall -Wextra -Wundef -Wshadow
ARCH     = -mcpu=cortex-m4 -mthumb -mfloat-abi=soft

CFLAGS   = $(ARCH) $(OPT) $(WARN) $(DEFS) $(addprefix -I,$(INCDIR)) -MMD -MP
LDFLAGS  = $(ARCH) -T loader.ld -nostartfiles -Wl,--gc-sections \
           -Wl,-Map=$(BUILD)/$(PROJECT).map,--cref -Wl,--print-memory-usage \
           --specs=nosys.specs --specs=nano.specs

OBJS     = $(addprefix $(BUILD)/,$(notdir $(CSRC:.c=.o)))
VPATH    = . $(FATFS)

.PHONY: all clean size
all: $(BUILD)/$(PROJECT).bin size

$(BUILD):
	mkdir -p $(BUILD)

$(BUILD)/%.o: %.c | $(BUILD)
	@echo "  CC   $<"
	@$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/$(PROJECT).elf: $(OBJS) loader.ld
	@echo "  LD   $@"
	@$(LD) $(OBJS) $(LDFLAGS) -o $@

$(BUILD)/$(PROJECT).bin: $(BUILD)/$(PROJECT).elf
	@$(CP) -O binary $< $@
	@$(OD) -h $< > $(BUILD)/$(PROJECT).sections
	@$(OD) -d $< > $(BUILD)/$(PROJECT).lst

size: $(BUILD)/$(PROJECT).elf
	@$(SZ) $<
	@echo "--- budget: 14336 bytes of loader flash (0x08000000..0x08003800)"
	@stat -c "    image: %s bytes" $(BUILD)/$(PROJECT).bin

clean:
	rm -rf $(BUILD)

-include $(wildcard $(BUILD)/*.d)
