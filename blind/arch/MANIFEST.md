# ACT4 ELFs for Fermata

Built from `riscv-arch-test` commit `1c3e9f2a89e103eeed0a3e6ba1bc699f100fd481`
(current `main` on 2026-11-14) with:

- LLVM/clang 23.1.3, target `riscv32`, `-march=rv32e_zicsr_zifencei` (or
  `..._zca`), `-mabi=ilp32e`, `ld.lld`
- RISC-V Sail 0.16 (`sail_riscv_sim`)
- riscv-unified-db 0.1.18 (`udb`, Ruby)

Each ELF is a self-checking ACT test.  The DUT configuration is
`arch/config/fermata/`; the build is one command:

    arch/build.sh

It regenerates the CSV-driven test sources (the E base suite is
handwritten in the checkout and is not regenerated), compiles the E and Zca
suites, and copies the final ELFs to `arch/elfs/`.  `arch/check_ref.sh` runs every
ELF on Sail and checks that the last test writes 1 to `0x0000_FFF0`.

UDB 0.1.18 has no E base-ISA extension definition, so
`arch/config/fermata/udb/ext/E.yaml` is a local UDB overlay (named by
`arch_overlay: fermata`) that declares E for the framework; `arch/build.sh`
copies it into UDB's custom-ISA path before running `act`.

## Result

`arch/check_ref.sh` on the clean build: **64/64 ELFs pass** (Sail is
stopped at each ELF's `fermata_halt_pass` label, which the script confirms
holds `ebreak`; Sail cannot retire that instruction because the DUT has no
trap handler.  The data-SRAM dump contains 1 at `0x0000_FFF0`).  The suite has 38 E tests and 26 Zca tests.

## Termination and console

`RVMODEL_BOOT` first clears `0x0000_FFF0` and `0x0000_FFF4` (so a test
that traps before reaching its end leaves 0, not stale SRAM).  The pass
path, `RVMODEL_HALT_PASS`, does:

    li x1, 1
    li x5, 0x0000fff0
    sw x1, 0(x5)
    ebreak

`RVMODEL_HALT_FAIL` stores 0 to the same word and executes `ebreak`.  There
is no console, so `RVMODEL_IO_WRITE_STR` and `RVMODEL_IO_INIT` are empty.
The PASS/FAIL strings the framework builds are therefore never printed; the
bench's only result is the word at `0x0000_FFF0` (and the halt).

Each ELF has two `PT_LOAD` segments: the code segment is `R E` at
`0x0001_0000`, and the data segment is `RW` at `0x0000_0000`.  A loader must
place both; a flat binary taken only from the entry point will not contain
the initialized data.

## ELF list

`Code` is the sum of the allocated executable sections `.text.init`,
`.text.rvtest` and `.text.rvmodel`; it includes the ACT framework's failure
code and the `.p2align` padding inside `.text.rvtest`.  `Data` is the sum of
allocated non-executable sections (`.data`, `.bss`, `.rodata`; the stack is
a linker location-counter reservation, not a section, and is 128 bytes for
these assembly tests).  Sizes come from `llvm-size -A`.  Instruction SRAM
is 64 KiB at `0x0001_0000`; data SRAM is 64 KiB at `0x0000_0000`.

| Extension | Test | Code (B) | Data (B) |
|---|---|---:|---:|
| E | `E-add-00` | 25148 | 31632 |
| E | `E-addi-00` | 21052 | 35664 |
| E | `E-and-00` | 25148 | 31632 |
| E | `E-andi-00` | 21052 | 35664 |
| E | `E-auipc-00` | 12860 | 11344 |
| E | `E-beq-00` | 49724 | 29584 |
| E | `E-bge-00` | 49724 | 29584 |
| E | `E-bgeu-00` | 49724 | 29792 |
| E | `E-blt-00` | 49724 | 29584 |
| E | `E-bltu-00` | 49724 | 29792 |
| E | `E-bne-00` | 49724 | 29584 |
| E | `E-fence-00` | 12860 | 27520 |
| E | `E-jalr-00` | 16956 | 13296 |
| E | `E-lb-00` | 12860 | 13344 |
| E | `E-lbu-00` | 12860 | 13424 |
| E | `E-lh-00` | 12860 | 13120 |
| E | `E-lhu-00` | 12860 | 13200 |
| E | `E-lui-00` | 12860 | 11264 |
| E | `E-lw-00` | 12860 | 13008 |
| E | `E-nop-00` | 12860 | 8784 |
| E | `E-or-00` | 25148 | 31344 |
| E | `E-ori-00` | 21052 | 35344 |
| E | `E-sb-00` | 16956 | 13232 |
| E | `E-sh-00` | 16956 | 12960 |
| E | `E-sll-00` | 25148 | 31632 |
| E | `E-slli-00` | 16956 | 19936 |
| E | `E-slt-00` | 25148 | 31616 |
| E | `E-slti-00` | 21052 | 35664 |
| E | `E-sltiu-00` | 21052 | 35984 |
| E | `E-sltu-00` | 25148 | 31888 |
| E | `E-sra-00` | 25148 | 31632 |
| E | `E-srai-00` | 16956 | 19936 |
| E | `E-srl-00` | 25148 | 31632 |
| E | `E-srli-00` | 16956 | 19936 |
| E | `E-sub-00` | 25148 | 31632 |
| E | `E-sw-00` | 16956 | 12816 |
| E | `E-xor-00` | 25148 | 31632 |
| E | `E-xori-00` | 21052 | 35664 |
| Zca | `Zca-c.add-00` | 21052 | 29536 |
| Zca | `Zca-c.addi-00` | 16956 | 26480 |
| Zca | `Zca-c.addi16sp-00` | 12860 | 13760 |
| Zca | `Zca-c.addi4spn-00` | 21052 | 29744 |
| Zca | `Zca-c.and-00` | 16956 | 26960 |
| Zca | `Zca-c.andi-00` | 16956 | 25744 |
| Zca | `Zca-c.beqz-00` | 12860 | 11312 |
| Zca | `Zca-c.bnez-00` | 12860 | 11312 |
| Zca | `Zca-c.j-00` | 33340 | 10224 |
| Zca | `Zca-c.jal-00` | 33340 | 10288 |
| Zca | `Zca-c.jalr-00` | 12860 | 10096 |
| Zca | `Zca-c.jr-00` | 12860 | 10000 |
| Zca | `Zca-c.li-00` | 12860 | 14800 |
| Zca | `Zca-c.lui-00` | 12860 | 14784 |
| Zca | `Zca-c.lw-00` | 12860 | 12576 |
| Zca | `Zca-c.lwsp-00` | 12860 | 14512 |
| Zca | `Zca-c.mv-00` | 12860 | 13664 |
| Zca | `Zca-c.nop-00` | 12860 | 12592 |
| Zca | `Zca-c.or-00` | 16956 | 26768 |
| Zca | `Zca-c.slli-00` | 16956 | 25440 |
| Zca | `Zca-c.srai-00` | 16956 | 24976 |
| Zca | `Zca-c.srli-00` | 16956 | 24976 |
| Zca | `Zca-c.sub-00` | 16956 | 26960 |
| Zca | `Zca-c.sw-00` | 12860 | 12800 |
| Zca | `Zca-c.swsp-00` | 16956 | 15376 |
| Zca | `Zca-c.xor-00` | 16956 | 26960 |

## Left out

The checkout has 2,174 test sources.  64 are selected and built.  One more
is selected by the DUT configuration but cannot be linked; the other 2,109
are not applicable to this DUT.

### Selected but excluded: 1

| Test | Reason |
|---|---|
| `rv32e/E/E-jal-00.S` | Needs about 123 KiB of instruction memory: the generator emits `.p2align` 2 through 13 for the JAL offset coverpoints, and `.text.rvtest` alone is 123,072 bytes when linked into a larger region, so the 64 KiB `imem` fit assertion fails.  It would fit in a larger simulation SRAM, but the target is 64 KiB. |

### Not selected by the UDB configuration: 2,109

The framework only selects tests whose `REQUIRED_EXTENSIONS` and `MXLEN`
match the UDB configuration (E, C/Zca, Zicsr, Zifencei, MXLEN 32; Sm is
declared only to make `MXLEN` expressible and `include_priv_tests` is
false).  The remainder falls into these groups:

| Suite(s) | Tests | Why not run |
|---|---:|---|
| `rv32i/I` (39), `rv32i/Zca` (26) | 65 | RV32I base tests.  They use x16-x31, which do not exist on RV32E; the E-specific equivalents (`rv32e/E`, `rv32e/Zca`) are the ones built. |
| `rv32i/Zicsr` (6) | 6 | Requires I, and tests the standard M-mode CSRs (`mscratch`, `mtvec`, `mepc`, `mcause`, ...) that `specs/isa.md` section 3 does not implement; the test also expects illegal-CSR traps, which need a trap handler. |
| `rv32i/Zicntr` (2) | 2 | Requires I, `time` and `instret`; Fermata has only `cycle`/`mcycle` (and `cycleh`/`mcycleh`) in section 3. |
| `rv32i/Zifencei` (1) | 1 | Requires I.  `fence.i` itself is a no-op on Fermata, but the only ACT test for it is in the I-base corpus. |
| `rv32i` FP: `D` (106), `F` (80), `Zfa` (45), `Zfh` (115), `Zfhmin` (14), `Zfbfmin` (6), `Zcf` (4), `Zcd` (4) | 374 | No F, D or floating-point extension. |
| `rv32i` M/bitmanip: `M` (8), `Zmmul` (4), `Zba` (3), `Zbb` (18), `Zbc` (3), `Zbkb` (12), `Zbkc` (2), `Zbkx` (2), `Zbs` (8), `Zicond` (2) | 62 | No M, Zmmul or B/bitmanip. |
| `rv32i` atomics: `Zaamo` (9), `Zabha` (18), `Zacas` (4), `Zalrsc` (2) | 33 | No A extension. |
| `rv32i` compressed extras: `Zcb` (11), `Zcmop` (8) | 19 | No Zcb/Zcmop; only Zca is implemented. |
| `rv32i` crypto: `Zknd` (2), `Zkne` (2), `Zknh` (10), `Zksed` (2), `Zksh` (2) | 18 | No scalar crypto extensions. |
| `rv32i` cache/hint/misc: `Zicbom` (3), `Zicbop` (3), `Zicboz` (1), `Zicclsm` (13), `Zihintntl` (8), `Zihintpause` (1), `Zihpm` (2), `Zimop` (40), `Zibi` (2) | 73 | Not implemented. |
| `rv32e` missing extensions: `M` (8), `Zmmul` (4), `Zba` (3), `Zbb` (18), `Zbs` (8), `Zcb` (11) | 52 | No M, Zmmul, B or Zcb. |
| `rv64e/*` | 153 | RV64E; Fermata is RV32. |
| `rv64i/*` | 729 | RV64I; Fermata is RV32E. |
| `priv/*` (`PMP` 144, `Sv` 294, `Svade` 8, `Svadu` 24, `Svbare` 3, `Svinval` 8, `Svnapot` 15, `Svpbmt` 18, `Svvptc` 8) | 522 | Needs S/U/H mode, PMP or an MMU, and a trap handler with `mtvec`/`mepc`/`mcause`/`mtval`; Fermata has none (machine mode only, all traps halt the hart). |
| **Total not selected** | **2,109** | |

## `specs/isa.md` points that needed a choice

These are also recorded in `NOTES.md`.

1. **`fence.tso` and reserved `fence` encodings.**  Section 2 says `fence`
   and `fence.i` are no-ops, but does not say whether `fence.tso`
   (`fm = 1000`, `pred = succ = RW`) or the reserved `fm` encodings are
   accepted.  ACT's `E-fence-00` contains them and passes on Sail with every
   `fence` treated as a no-op.  The ELF is included; the DUT must decode all
   MISC-MEM fence encodings as no-ops, or this test will halt on an illegal
   instruction (there is no trap handler to report it).

2. **Traps cannot be handled.**  Section 1 makes any fault, `ecall` or
   `ebreak` halt the hart with `dcsr.cause = 7`, and the debugger is the
   trap handler.  Therefore `STANDARD_SM_SUPPORTED` is deliberately left
   undefined: the framework must not emit an `mtvec`/`mepc`/`mcause` prolog,
   which would write CSRs that do not exist.  Every test that expects to
   trap (including all of `priv/`, `Zicsr`, and illegal-instruction tests)
   is excluded.

3. **Missing CSRs are illegal.**  Section 3 says writing a missing or
   read-only CSR is illegal.  That makes the standard `Zicsr` suite
   inapplicable: it writes `mscratch`, `mtvec`, `mepc`, `mcause` and
   `mtval`, none of which exist.  It also means `mstatus` writes (ignored in
   section 3) cannot be tested by the standard boot prolog.

4. **Misaligned access cause.**  Section 1/section 4 say misaligned loads
   and stores fault and halt the hart, but do not name the `dcsr.cause`
   value or whether the address is reported anywhere (there is no `mtval`).
   Sail is configured to raise an alignment exception, matching "fault";
   no selected test performs a misaligned access.

5. **Instruction memory cannot be read or written by loads/stores.**
   Section 4 says firmware cannot load or store the instruction SRAM, and
   such an access faults.  Sail 0.16 rejects a `MainMemory` region that is
   not readable and writable, so `sail.json` marks the `0x0001_0000` region
   readable/writable as well.  No selected test accesses it with a load or
   store; the difference is a reference-model limitation, not a DUT model.

6. **Memory sizes.**  Section 4 describes 4 KiB of instruction SRAM and
   2 KiB of data SRAM on the chip.  These ELFs use the simulation-only
   enlargement to 64 KiB each (the task's map); they fit that map but not
   the chip's published 4 KiB/2 KiB.  `E-jal-00` does not fit even 64 KiB.

7. **`misa.X` / non-standard instructions.**  Section 3 gives
   `misa = 0x4080_0014`, including X, but does not enumerate what X covers;
   `NON_STANDARD_EXTENSION_IMPLEMENTED` is set because `pe.wait`, `pe.crc`
   and `pe.safe` exist.  ACT has no standard tests for those custom
   instructions, so they are not exercised here.

8. **`wfi` is a no-op.**  Section 2 says `wfi` exists and is a no-op, but
   the UDB `WFI_FINITE`/`WFI_U_MODE` parameters are about standard WFI
   behavior; both are false here.  No selected test uses `wfi`.
