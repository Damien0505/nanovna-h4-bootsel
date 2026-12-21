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
/* Smallest thing that can boot a relinked firmware: set VTOR, load the
 * application's stack pointer, branch to its reset handler. Nothing else.
 *
 * This exists for one job -- the first test on real hardware. Flashing a
 * relinked firmware on its own does not work: with 0x08000000 erased, the core
 * fetches 0xFFFFFFFF as its reset vector and faults before any of your code
 * runs. The trampoline fills in that vector and does nothing you have to
 * trust, so if the firmware comes up, the relink is sound and the loader is
 * the only thing still in question.
 *
 * Do not leave this installed. It cannot select anything and it cannot
 * recover: use the real loader once the relink is proven.
 */
#include <stdint.h>

#define APP_BASE 0x08004000U
#define SCB_VTOR (*(volatile uint32_t *)0xE000ED08U)

extern uint32_t __stack_top__;

__attribute__((noreturn)) void start(void);
__attribute__((noreturn)) void start(void) {
    const uint32_t *v = (const uint32_t *)APP_BASE;
    SCB_VTOR = APP_BASE;
    __asm volatile("dsb; isb");
    __asm volatile("msr msp, %0" : : "r"(v[0]) : );
    ((void (*)(void))v[1])();
    for (;;) { }
}

__attribute__((section(".vectors"), used))
void (* const g_vectors[])(void) = {
    (void (*)(void))&__stack_top__,
    (void (*)(void))start,
};
