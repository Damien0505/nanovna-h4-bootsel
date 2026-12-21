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

    /* Everything left in RAM is the stack, growing down from the top.
     * tinyPFA uses 0x20009FF0 for a DFU breadcrumb; the loader never writes
     * there, and the stack never reaches down that far from the top.        */
    __stack_top__ = ORIGIN(ram) + LENGTH(ram);

    /* Big transient buffers go in CCM so they cost no main RAM. */
    .ccm (NOLOAD) : ALIGN(4) { *(.ccm) *(.ccm.*) } > ccm

    /DISCARD/ : { *(.ARM.exidx*) *(.ARM.extab*) *(.comment) }
}
