TRGT = arm-none-eabi-
ARCH = -mcpu=cortex-m4 -mthumb -mfloat-abi=soft
all: trampoline.bin
trampoline.elf: trampoline.c trampoline.ld
	$(TRGT)gcc $(ARCH) -Os -ffreestanding -nostartfiles -Wall -Wextra \
	  -T trampoline.ld trampoline.c -o $@
trampoline.bin: trampoline.elf
	$(TRGT)objcopy -O binary $< $@
	@echo "--- trampoline: $$(stat -c%s $@) bytes"
clean:
	rm -f trampoline.elf trampoline.bin
