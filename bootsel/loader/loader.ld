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
 * Lives in the first 16 KB of flash; applications are linked at 0x08004000.
 * The last page of the loader region is the state page and is never part of
 * the loader image, so the loader can rewrite it without touching its code. */
MEMORY
{
    flash (rx)  : ORIGIN = 0x08000000, LENGTH = 14K    /* code + rodata + data LMA */
    state (r)   : ORIGIN = 0x08003800, LENGTH = 2K     /* one page, loader state */
    ram   (rwx) : ORIGIN = 0x20000000, LENGTH = 40K
    ccm   (rwx) : ORIGIN = 0x10000000, LENGTH = 8K
}

ENTRY(Reset_Handler)

__state_page__ = ORIGIN(state);
__app_base__   = 0x08004000;
__flash_end__  = 0x08040000;

SECTIONS
{
    .vectors : ALIGN(512) { KEEP(*(.vectors)) } > flash

    .text : ALIGN(4)
    {
        *(.text) *(.text.*)
        *(.rodata) *(.rodata.*)
        *(.glue_7) *(.glue_7t)
        . = ALIGN(4);
    } > flash

    .data : ALIGN(4)
    {
        __data_start__ = .;
        *(.data) *(.data.*)
        . = ALIGN(4);
        __data_end__ = .;
    } > ram AT > flash
    __data_load__ = LOADADDR(.data);

    .bss (NOLOAD) : ALIGN(4)
    {
        __bss_start__ = .;
        *(.bss) *(.bss.*) *(COMMON)
        . = ALIGN(4);
        __bss_end__ = .;
    } > ram

    /* Everything left in RAM is the stack, growing down from the top -- but
     * not from the very top.  tinyPFA keeps its DFU breadcrumb at 0x20009FF0
     * (BOOT_FROM_SYTEM_MEMORY_MAGIC_ADDRESS, F303 board.h) and reads it in
     * __early_init before .data/.bss init, because a system reset does not
     * clear RAM.  That is 16 bytes below the end of a 40 KB RAM, so a stack
     * top at ORIGIN+LENGTH puts the loader's fourth pushed word exactly on it.
     * An earlier comment here claimed the stack "never reaches down that far";
     * it reaches there immediately.
     *
     * In practice nothing broke, because a false trigger needs the stack to
     * leave 0xDEADBEEF there precisely.  But the loader resets into tinyPFA
     * (NVIC_SystemReset in main.c), so it runs with that word live, and a
     * one-in-four-billion silent jump into the ROM bootloader is not a thing
     * to leave standing for 16 bytes of stack.  Reserve them.               */
    __boot_breadcrumb__ = 0x20009FF0;
    __stack_top__ = __boot_breadcrumb__;
    ASSERT(__stack_top__ <= ORIGIN(ram) + LENGTH(ram),
           "stack top must be inside RAM")
    ASSERT(__bss_end__ <= __stack_top__,
           "bss has grown into the stack / breadcrumb reservation")

    /* Big transient buffers go in CCM so they cost no main RAM. */
    .ccm (NOLOAD) : ALIGN(4) { *(.ccm) *(.ccm.*) } > ccm

    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) }
}
