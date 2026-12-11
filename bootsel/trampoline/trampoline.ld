MEMORY
{
    flash (rx)  : ORIGIN = 0x08000000, LENGTH = 2K
    ram   (rwx) : ORIGIN = 0x20000000, LENGTH = 40K
}
ENTRY(start)
SECTIONS
{
    .vectors : ALIGN(512) { KEEP(*(.vectors)) } > flash
    .text    : ALIGN(4)   { *(.text*) *(.rodata*) } > flash
    __stack_top__ = ORIGIN(ram) + LENGTH(ram);
    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) }
}
