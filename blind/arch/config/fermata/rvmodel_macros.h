#ifndef _RVMODEL_MACROS_H
#define _RVMODEL_MACROS_H

/* Fermata has no console, no interrupts and no trap vector.  A test that
 * traps halts the hart; the bench reads 0x0000_FFF0 after the halt.
 *
 * STANDARD_SM_SUPPORTED is deliberately NOT defined: the framework must not
 * emit mtvec/mepc/mcause trap prologs, which write CSRs Fermata does not
 * implement.  Any unexpected trap therefore halts rather than being caught. */

#define RVMODEL_DATA_SECTION

/* Clear the result words before the test starts.  A trapped test then leaves
 * 0 (fail) at 0xFFF0 rather than whatever the data SRAM happened to contain.
 * Does not touch x1/ra, as required of RVMODEL_BOOT. */
#define RVMODEL_BOOT                  \
  li x5, 0x0000fff0       ;           \
  sw x0, 0(x5)            ;           \
  sw x0, 4(x5)

#define RVMODEL_HALT_PASS              \
  li x1, 1                ;            \
  li x5, 0x0000fff0       ;            \
  sw x1, 0(x5)            ;            \
  .global fermata_halt_pass ;          \
fermata_halt_pass:                     \
  ebreak                  ;            \
  j fermata_halt_pass

#define RVMODEL_HALT_FAIL              \
  li x1, 0                ;            \
  li x5, 0x0000fff0       ;            \
  sw x1, 0(x5)            ;            \
  .global fermata_halt_fail ;          \
fermata_halt_fail:                     \
  ebreak                  ;            \
  j fermata_halt_fail

/* No console.  The framework still calls these; they must be no-ops. */
#define RVMODEL_IO_INIT(_R1, _R2, _R3)
#define RVMODEL_IO_WRITE_STR(_R1, _R2, _R3, _STR_PTR)

#endif /* _RVMODEL_MACROS_H */
