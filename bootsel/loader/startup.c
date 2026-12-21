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
/* Minimal startup for the boot selector. No interrupts are used anywhere in
 * the loader, so the vector table carries only the stack pointer, the reset
 * handler and a trap for the faults that can still fire. */
#include "board.h"

extern uint32_t __data_start__, __data_end__, __data_load__;
extern uint32_t __bss_start__, __bss_end__;
extern uint32_t __stack_top__;

void loader_main(void);

static void fault_trap(void) {
    /* Nothing sane to do this early. Sit still so a debugger can see it and
     * so we never jump into a half-initialised application. */
    for (;;) { __asm volatile ("wfi"); }
}

void Reset_Handler(void) {
    const uint32_t *src = &__data_load__;
    uint32_t *dst = &__data_start__;
    while (dst < &__data_end__) *dst++ = *src++;
    for (dst = &__bss_start__; dst < &__bss_end__;) *dst++ = 0;

    /* Enable the cycle counter: the only time base the loader has. */
    CoreDebug->DEMCR |= CoreDebug_DEMCR_TRCENA_Msk;
    DWT->CYCCNT = 0;
    DWT->CTRL  |= DWT_CTRL_CYCCNTENA_Msk;

    loader_main();
    fault_trap();
}

__attribute__((section(".vectors"), used))
void (* const g_vectors[])(void) = {
    (void (*)(void))&__stack_top__,
    Reset_Handler,
    fault_trap,   /* NMI        */
    fault_trap,   /* HardFault  */
    fault_trap,   /* MemManage  */
    fault_trap,   /* BusFault   */
    fault_trap,   /* UsageFault */
};
