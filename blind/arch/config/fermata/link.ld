/* Fermata ACT memory map.
 *
 * fermata-verif enlarges the chip's SRAMs for simulation only:
 *   instruction SRAM  0x0001_0000 .. 0x0001_ffff  (64 KiB)
 *   data SRAM         0x0000_0000 .. 0x0000_ffff  (64 KiB)
 * The real chip has 4 KiB and 2 KiB respectively (specs/isa.md section 4);
 * the ELFs here fit the enlarged simulation map.
 *
 * Loads and stores cannot address the instruction SRAM on the DUT.  Sail
 * 0.16 refuses to configure a MainMemory region as execute-only, so its
 * memory.regions entry is readable/writable too; no selected test accesses
 * the instruction region with a load or store.
 */
IMEM_ORIGIN = 0x00010000;
IMEM_LENGTH = 0x00010000;
DMEM_ORIGIN = 0x00000000;
DMEM_LENGTH = 0x00010000;
TEST_BASE = IMEM_ORIGIN;
NUM_HARTS = 1;

STACK_SIZE = 0x1000;

OUTPUT_ARCH( "riscv" )
ENTRY(rvtest_entry_point)

MEMORY
{
  imem (rx) : ORIGIN = IMEM_ORIGIN, LENGTH = IMEM_LENGTH
  dmem (rw) : ORIGIN = DMEM_ORIGIN, LENGTH = DMEM_LENGTH
}

PROVIDE(__stack_size = STACK_SIZE);
PROVIDE(__num_harts = NUM_HARTS);

SECTIONS
{
  ASSERT(TEST_BASE >= ORIGIN(imem) && TEST_BASE < ORIGIN(imem) + LENGTH(imem),
         "TEST_BASE is outside the instruction SRAM; update link.ld")

  .text.init   TEST_BASE : { *(.text.init) } > imem
  .text.rvtest . : { *(.text.rvtest) *(.text.rvtest.*) } > imem

  /* The RVMODEL expansion differs between the signature build and the
   * self-checking build, so it must not shift any test code or data.  It sits
   * after the test body in the separate instruction region; data lives in a
   * separate region and its addresses cannot move when this grows. */
  .text.rvmodel . : { *(.text.rvmodel) *(.text.rvmodel.*) *(.text) *(.text.*) } > imem

  .rodata ORIGIN(dmem) : { *(.rodata) *(.rodata.*) *(.srodata) *(.srodata.*) } > dmem
  .data   ALIGN(ORIGIN(dmem) + SIZEOF(.rodata), 16) : { *(.data) *(.data.*) *(.sdata) *(.sdata.*) } > dmem

  . = ALIGN(16);
  .bss . : {
    __bss_start = .;
    *(.sbss) *(.sbss.*) *(.bss) *(.bss.*) *(COMMON)
    . = ALIGN(16);
    __bss_end = .;
  } > dmem

  . = ALIGN(16);
  __stack_bottom = .;
  . += __stack_size * __num_harts;
  __stack_top = .;

  /* Sail's HTIF lives here in the signature-generation build. */
  .tohost . : { *(.tohost) } > dmem

  _end = .;

  ASSERT(_end <= ORIGIN(dmem) + LENGTH(dmem),
         "ACT data/stack exceeds the data SRAM; increase DMEM_LENGTH in link.ld and sail.json")
  ASSERT(ADDR(.text.rvmodel) + SIZEOF(.text.rvmodel) <= ORIGIN(imem) + LENGTH(imem),
         "ACT code exceeds the instruction SRAM; increase IMEM_LENGTH in link.ld and sail.json")
}
