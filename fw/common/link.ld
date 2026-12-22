/* Fermata memory map: code in the instruction SRAM, everything else in the
   data SRAM. Each hart's stack is a quarter of the top 1 KB. */
MEMORY {
    IMEM (rx) : ORIGIN = 0x00010000, LENGTH = 4K
    DMEM (rw) : ORIGIN = 0x00000000, LENGTH = 2K
}
ENTRY(_start)
SECTIONS {
    .text : { KEEP(*(.text.start)) *(.text .text.*) } > IMEM
    .rodata : { *(.rodata .rodata.* .srodata .srodata.*) } > DMEM
    /* word-aligned: crt0's bss_ready is a word, and crt0 clears .bss a word at a time */
    .data : ALIGN(4) { *(.data .data.* .sdata .sdata.*) } > DMEM
    .bss (NOLOAD) : ALIGN(4) { __bss_start = .; *(.bss .bss.* .sbss .sbss.* COMMON) . = ALIGN(4); __bss_end = .; } > DMEM
    __stack_top = ORIGIN(DMEM) + LENGTH(DMEM);
    /DISCARD/ : { *(.comment) *(.riscv.attributes) }
}
