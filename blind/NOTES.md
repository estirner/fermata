# NOTES

Reference versions used for this suite:

- *The RISC-V Instruction Set Manual, Volume I: Unprivileged Architecture*,
  version 20240411 (chapter 26, "C" extension).  Cited below as "the manual".
- LLVM `llvm-mc` 23.1.3 (`/usr/bin/llvm-mc`), the suite's independent RVC
  oracle.
- Greg Cook's *Catalogue of parametrised CRC algorithms*,
  `reveng.sourceforge.io/crc-catalogue/all.htm`, for the five algorithms'
  parameters and check values.
- USB 2.0 specification, chapters 7 and 8 (NRZI, bit stuffing, SYNC, EOP,
  PIDs, CRC5 and CRC16, the device's response time), for `fermata_lane`.
- IEEE 802.3 clause 14 (10BASE-T: Manchester, preamble, SFD, CRC-32, TP_IDL,
  link pulses), for `fermata_lane`.
- iverilog 13.0 (simulation), Verilator 5.052 (lint only), Python 3.14
  standard library (vector generation).

The suite's own reading of the manual is implemented twice and compared:
`tests/gen_rvc_vectors.py:expand_manual()` (manual table) and the llvm-mc
path in the same file (disassemble with `-mattr=+c`, write the manual's
expansion in assembly, assemble it without `+c`).

## fermata_rvc

### What the suite checks

| check | content |
|---|---|
| `rvc_pass_through` | 10,005 random 32-bit words with `in[1:0] == 2'b11`: `out == in`, `compressed == 0`, `illegal == 0` |
| `rvc_all16` | all 65,536 values of `in[15:0]`, each driven twice with two independent random upper halves; expectations from the manual table |
| `rvc_llvm_oracle` | all 49,152 compressed encodings, expectations from llvm-mc |

Total legal/illegal split over the 49,152 compressed encodings: 28,823 legal,
20,329 illegal.  llvm-mc and the manual agree on legality and on the 32-bit
expansion for every one of them; **no disagreements were found**, so no
manual override was applied to `vec_rvc_llvm.txt` (the generated
`tests/vectors/llvm_disagreements.txt` contains only its header).

llvm-mc is used exactly as `specs/rvc.md` describes: each 16-bit encoding is
disassembled with `-triple=riscv32 -mattr=+c -M no-aliases`; the instruction
it names is rewritten into the base instruction the manual gives as its
expansion (`c.mv rd, rs2` → `add rd, x0, rs2`, `c.lui rd, imm20` → `lui rd,
imm20`, and so on) and assembled with `-triple=riscv32` and no `+c`.  HINT
encodings are disassembled by llvm-mc as their compressed mnemonic (`c.nop 5`,
`c.add zero, ra`, ...), so they are expanded by the same manual rules as the
non-HINT forms.  Encodings llvm-mc rejects are illegal.

### Spec/manual points that needed a choice

1. **`out` when `illegal = 1`.**  `specs/rvc.md` rule 6 says don't-care.  The
   model drives 0; the testbench does not compare `out` for any encoding the
   manual calls illegal.  No constraint is added.

2. **C.LUI with `rd = x0` and `imm = 0` (e.g. 0x6001).**  The manual says both
   "the code points with `imm=0` are reserved" and "the remaining code points
   with `rd=x0` are HINTs".  Choice: the reserved rule wins when `imm=0`, so
   0x6001 is illegal.  llvm-mc also rejects it.

3. **C.LUI / C.ADDI16SP share funct3 = 011.**  `rd = 2` selects C.ADDI16SP;
   every other `rd` (including 0) is C.LUI.  C.ADDI16SP with `nzimm = 0`
   (0x6101) is reserved → illegal.  For both forms the reserved condition is
   the 6-bit field `{ci[12], ci[6:2]} == 0`.

4. **C.LUI immediate width.**  C.LUI loads the sign-extended 6-bit field into
   bits 17-12; `out` therefore has the U-type immediate `{{14{ci[12]}},
   ci[12], ci[6:2]}`.  Examples: 0x6505 (`c.lui a0, 1`) → 0x00001537, and
   0x7501 (`c.lui a0, -32`) → 0xfffe0537.  This is the manual's bit-for-bit
   expansion, not llvm's `%hi` syntax.

5. **C.ADDI with `rd = x0`.**  All imm values are legal: `imm=0` is C.NOP and
   `imm≠0` is a HINT (manual §26.5.5 and Table 35).  Expansion is
   `addi x0, x0, imm`; e.g. 0x0005 → 0x00100013, 0x0001 → 0x00000013.
   C.ADDI with `rd≠x0, imm=0` is also a HINT, expansion `addi rd, rd, 0`.

6. **C.LI with `rd = x0` (HINT).**  Legal by rule 4; expansion
   `addi x0, x0, imm` (0x4001 → 0x00000013).

7. **C.LUI with `rd = x0`, `imm≠0` (HINT).**  Legal; expansion `lui x0, imm`.

8. **C.MV with `rd = x0` (HINT).**  Legal; expansion `add x0, x0, rs2`.
   C.MV with `rs2 = x0` is not C.MV: it is C.JR, and C.JR with `rs1 = x0`
   (0x8002) is reserved → illegal.

9. **C.ADD with `rd = x0` (HINT), including the Zihintntl code points
   `rs2 = x2..x5` (0x900a, 0x9012, 0x901a, 0x9022).**  All legal HINTs;
   expansion `add x0, x0, rs2` (0x900a → 0x00200033).  llvm-mc with `+c` only
   prints these as `c.add zero, sp/tp/t1/s0`, not as `c.ntl.*`, so no
   disagreement arises.  The manual notes that RVC HINTs need not expand to
   their RVI HINT counterparts; rule 4 of the spec nevertheless fixes the
   expansion to the underlying base instruction, which is what the model does.

10. **C.SRLI / C.SRAI / C.SLLI `shamt[5] = 1` in RV32** (bit 12 set).
    The manual designates these code points for custom extensions in RV32C,
    so they are illegal (rule 5), including when `rd = x0` for C.SLLI: the
    HINT exception explicitly excludes `shamt[5]=1` in RV32.  Cases: 0x9001
    (C.SRLI, `shamt[5]=1`) and 0x1002 (C.SLLI `shamt[5]=1`, `rd=0`) are
    illegal; llvm-mc agrees.

11. **`shamt = 0` for C.SRLI / C.SRAI / C.SLLI in RV32.**  These are HINTs
    (legal), not shifts by 64 (that is RV128C).  Expansions are `srli rd',
    rd', 0` (0x8001 → 0x00045413), `srai rd', rd', 0` (0x8401 →
    0x40045413) and `slli rd, rd, 0` (0x0002 → 0x00001013).

12. **Floating point and RV64/RV128 encodings.**  RV32 has no F/D, and
    Fermata has neither Zcf nor Zcd, so C.FLD, C.FLW, C.FSD, C.FSW, C.FLDSP,
    C.FLWSP, C.FSDSP and C.FSWSP are all illegal (0x2000, 0x6000, 0xa000,
    0xe000, 0x2002, 0x6002, 0xa002, 0xe002 in their base forms).  In RV32 the
    same funct3 slots would be C.LD/C.SD on RV64/128, also illegal here.
    C.JAL (quadrant 1, funct3 001) is the RV32 instruction and is legal,
    expanding to `jal x1, offset` (0x2001 → 0x000000ef).

13. **Reserved and extension encodings.**  Quadrant 0 funct3 = 100 is plain
    "Reserved" in the manual (Zcb would put C.LBU/C.LH/C.SB/C.SH there);
    quadrant 1 MISC-ALU funct2 = 11 with bit 12 set is RV64C C.SUBW/C.ADDW
    and two reserved rows (Zcb would put C.MUL/C.ZEXT.* there); quadrant 2
    funct3 = 001/011/101/111 are the floating-point stack forms; all of these
    belong to extensions Fermata lacks or are reserved, so all are illegal.
    Case 0x9c01 (C.SUBW encoding) → illegal.

14. **C.ADDI4SPN with `nzuimm = 0`** (any `rd'`, e.g. 0x0004) is reserved;
    every non-zero `nzuimm` is legal and zero-extended: `addi rd', x2,
    nzuimm` (0x1ffc → `addi a5, sp, 1020` = 0x3fc10793).

15. **C.LWSP with `rd = x0`** is reserved (0x4002 illegal).  C.LWSP/ C.SWSP
    offsets are zero-extended and scaled by 4; C.LW/C.SW likewise.

16. **C.JR / C.JALR.**  C.JR is `jalr x0, 0(rs1)` and requires `rs1≠x0`;
    C.JALR is `jalr x1, 0(rs1)`.  The C.JALR encoding with `rs1 = x0` does not
    exist because that code point (0x9002) is C.EBREAK (expansion 0x00100073).

17. **C.JAL link address.**  The manual notes that C.JAL links `pc+2`, not
    `pc+4`; the block only produces `jal x1, offset` (the same offset field),
    so the 2-byte link semantics belong to the core, outside this contract.

18. **Rule 7 (E-base registers).**  The expander must not reject 5-bit
    register fields naming x16-x31.  The model passes every 5-bit field
    through unchanged; e.g. 0x8a16 (`c.mv x20, x5`) → 0x00500a33
    (`add x20, x0, x5`), and the all-16 vector set covers all such fields.

19. **Rule 2 (upper half ignored).**  Every 16-bit code in `rvc_all16` is
    driven with two different random upper halves and must produce identical
    `out`/`illegal`/`compressed`; 32-bit words are covered separately.

20. **`compressed` output for a 32-bit word.**  Rule 1 fixes
    `compressed = 0`; `illegal = 0`; `out = in`, including when `in[15:0]`
    would itself look illegal.  Covered by `rvc_pass_through`.

## fermata_crc

### What the suite checks

| check | content |
|---|---|
| `crc_random` | 20,000 random `state`/`poly`/`nsel`/`msb` vectors over all four `nsel` and both `msb` values, against a bit-by-bit Python model |
| `crc_catalogue_8step` | the five catalogue check values over `123456789`, one 8-step call per byte |
| `crc_catalogue_4step` | the same, two 4-step calls per byte |
| `crc_catalogue_2step` | the same, four 2-step calls per byte |
| `crc_catalogue_1step` | the same, eight 1-step calls per byte |

The five algorithms, parameters transcribed from the catalogue, and the
layout given to the block:

| algorithm | w | poly | init | refin/refout | xorout | check | poly input | register |
|---|---|---|---|---|---|---|---|---|
| CRC-32/ISO-HDLC | 32 | 0x04c11db7 | 0xffffffff | true/true | 0xffffffff | 0xcbf43926 | 0xedb88320 | low |
| CRC-16/USB | 16 | 0x8005 | 0xffff | true/true | 0xffff | 0xb4c8 | 0x0000a001 | low |
| CRC-5/USB | 5 | 0x05 | 0x1f | true/true | 0x1f | 0x19 | 0x00000014 | low |
| CRC-16/XMODEM | 16 | 0x1021 | 0x0000 | false/false | 0x0000 | 0x31c3 | 0x10210000 | high |
| CRC-32/BZIP2 | 32 | 0x04c11db7 | 0xffffffff | false/false | 0xffffffff | 0xfc891918 | 0x04c11db7 | high |

Every check value above was recomputed from the catalogue parameters with
the block's step recurrence before being written to the vectors; all 20
(5 algorithms x 4 step sizes) match the published values.

### Spec points that needed a choice

1. **`nsel` mapping.**  0, 1, 2, 3 select 1, 2, 4, 8 steps (explicit in the
   spec); the model chains 8 step functions and selects `s1`, `s2`, `s4`,
   `s8`.  The testbench holds `nsel`/`msb`/`poly` fixed for a whole byte, as
   the spec's firmware model implies.

2. **"All shifts are logical and 32 bits wide; the bit shifted out is
   dropped."**  Implemented with unsigned 32-bit shifts; the shifted-out bit
   is bit 0 for `msb=0` and bit 31 for `msb=1`.  No width masking of the
   register is performed.

3. **Reflected CRC of width < 8 (CRC-5/USB).**  The spec says a byte enters
   as `state ^ byte`, without restricting it to the `w` register bits.  Read
   literally, a full byte is XORed into the 32-bit state, so for `w=5` three
   data bits sit above the register during the 8 steps.  This is still
   exactly the bit-at-a-time CRC: data bit `k` reaches `s[0]` at step `k`,
   which is where the bit-serial algorithm injects it.  The suite follows
   the literal rule (no masking) and reproduces the published CRC-5/USB
   check 0x19, which confirms the reading.  A firmware that masks `state` to
   5 bits before XORing would get the same answer for this input only if the
   mask is applied anyway; the block itself is unconstrained here.

4. **MSB-first register placement.**  `init` is placed at bits
   `[31:32-w]`, `poly` is `poly << (32-w)` (CRC-16/XMODEM → 0x10210000), the
   data byte enters as `byte << 24`, and the final value is
   `state >> (32-w)`, then `^ xorout`.  Verified by CRC-16/XMODEM and
   CRC-32/BZIP2.

5. **Reflection around the block.**  `refin` is expressed by using the
   reflected polynomial and the low-bit register layout; `refout` would need
   a final reflection of the `w`-bit result.  All five catalogue algorithms
   have `refin == refout`, so the suite applies no extra reflection after the
   block.  The block API has no way to express `refin != refout`; the suite
   asserts `refin == refout` in `gen_crc_vectors.py` rather than silently
   guessing.

6. **Final XOR and truncation are outside the block.**  The spec says "with
   each algorithm's init, reflection and final XOR applied around it"; the
   testbench applies init before the first call and `xorout` after the last
   one, and compares the `w`-bit result zero-extended to 32 bits (e.g.
   0x0000b4c8 for CRC-16/USB).

7. **8 bits per byte with n-step calls.**  Each byte is driven with
   `8 / (1 << nsel)` block calls, the data XORed in at the byte boundary
   only.  This is the spec's "8-step calls ... and again with 1-, 2- and
   4-step calls in place of 8".

8. **Random vectors vs. catalogue vectors.**  Random vectors check the step
   recurrence itself (including arbitrary polynomials, zero, all-ones and
   the two catalogue polynomials) but their expectations come from the
   suite's own Python model; the catalogue checks are the independent anchor
   to published values.  Neither source is the Verilog model.

## fermata_lane

The lane's contract is `specs/lane.md`, version 1.6.  1.5 adds what a real
line and a clock line need: SE0LEN and the Manchester pair's held level,
AVG, DUPLEX, CLKIN, CLKPOL, CLKOUT, ENDMODE 3 and `rx_sel`, every one of
them off when its field is 0 (the lane is then the 1.4 lane, proven in
`formal/lane15`); 1.6 fixes five points this suite's round on 1.5 found
open: what AVG truncates, when a pushed entry shows, when a reply starts,
a Manchester pair with equal halves inside a unit, and what one clock
behind means for `at_safe`.  Earlier versions: 1.1 adds TXGO bit 19, flush;
1.2 states the transmit timing, when an entry leaves the TX FIFO, the reply
delay and that bits outside a register's fields read 0; 1.3 counts a start
scheduled by a TXGO cycle against `at_safe`, found by proof 2; 1.4 adds the
parameter FULL, lane 1 having no reply engine.  `tests/tb_lane.v`
instantiates lane 0 with FULL = 1 and lane 1 with FULL = 0, as the stub
says.
`model/fermata_lane.v` is this repo's implementation; `tests/tb_lane.v`
instantiates it twice exactly as `stubs/fermata_lane.v` says (lane 0 with
`TXD_DEPTH` 6, `RXD_DEPTH` 8, `HAS_MBOX` 1; lane 1 with 2, 2, 0), and each
check runs one scenario from a command file.  `tests/lane_proto.py` holds the
suite's own encoders and decoders: USB SYNC/PID/NRZI/bit stuffing/CRC5/CRC16,
10BASE-T preamble/SFD/Manchester/CRC-32, and the CAN-like any-level stuffing
with an MSB-first CRC-15.  They are written from the references the spec
names, not from any implementation of the lane.

### What the suite checks

| check | content |
|---|---|
| `lane_bus` | reset values; every register's read-back (written with only the bits of its named fields); the bus rule (rdata one clock after `raddr`, a W access reflected in the same clock); RXD pop only with the W read strobe, its bit 31 and 0 when empty; TXD free count, TXGO busy/armed; STAT layout and write-1-to-clear of bits 4-7 and 9; TXOVF; `ev` and `at_safe` levels |
| `lane_tx` | a whole 96-bit low-speed DATA packet from six FIFO entries (with a stuffed bit) decoded from the line, SYNC, PID complement and CRC16 included; a reply word started by TXGO "now" and by "at cycle"; TXOVF on a full FIFO; a flood of six entries; TXGO bit 19 flush (spec 1.1), disarm+flush, and a flush during a packet being ignored |
| `lane_usb_in` | NAK to an IN token (decoded PID and the DELAY timing against TEND and against USB's 2..6.5 bit times); no reply and no `trig` for another address or a bad CRC5; `TSTAMP`, `UNIT`, `STAT`, `ev`; a second endpoint still NAKs |
| `lane_usb_armed` | an armed packet (two entries) sent on the IN to its endpoint and used up; NAK afterwards; an IN to another endpoint leaves the arm; TXGO while armed is ignored |
| `lane_usb_setup` | SETUP + DATA0: ACK, the eight bytes in MBOX0/MBOX1, MBFULL, no RX FIFO entry; MBOX1's write clears MBFULL; a newer SETUP replaces it; a bad CRC16 stores nothing and sends nothing |
| `lane_usb_out` | OUT + DATA1: ACK, both units in the eight-deep FIFO with their exact words, `last` and flags; two peeks do not pop; eight reads then 0; OVERRUN on a third pair and its clear |
| `lane_usb_parked` | the parked column of section 1: NAK to IN (and the arm untouched), NAK after OUT+DATA with nothing pushed, SETUP still accepted with ACK into the mailbox, and after unparking the arm is still there |
| `lane_sched_safe` | 1.3: with a start scheduled by a TXGO cycle the lane is not at a safepoint from the clock after the write until the packet has gone and it is hunting again; with the same packet only armed it stays at a safepoint (and while parked), and nothing is transmitted |
| `lane_usb_reset` | a 100-clock SE0 does not set BUSRESET, 300 clocks does, it is sticky and clearable, and the lane still answers |
| `lane_eth_tx` | a 61-byte 10BASE-T frame streamed through the two-entry FIFO and decoded from the line: preamble, SFD, destination, source, length, payload and a **correct CRC-32 FCS** |
| `lane_eth_rx` | the same frame received (RXD polled, the FIFO is two deep) with the words checked, `crca_ok` set on the last entry and `err` clear |
| `lane_eth_pulse` | link pulses with PPER 99: three pulses of (99+1)x16 clocks and PW+1 = 3 clocks wide, and two more while `parked` |
| `lane_eth_pulse16ms` | the real setting PPER 59999, PW 5: one pulse 960000 clocks after PEN, 6 clocks wide (captured only around it) |
| `lane_full0` | 1.4, lane 1: ACT0-7, MATCH1, CARE1, REPLY and CRCB read 0 after writes of all ones; MATCH0/CARE0, CRCA and CFG still store; a TXGO bit-17 write arms nothing (TXGO and STAT read 0, the entry stays, nothing is sent); two units with the MATCH0/CARE0 match reach the RX FIFO with `crcb_ok` 0, `arm_ok` 1 and `pat_ok` 1, and each pulses `trig` once even though the ACT0 write asked for QUIET and NEEDCRC |
| `lane_alien_can` | NRZ with STUFF 5 STUFFANY 1 and an MSB-first CRC-15: a frame transmitted through the two-entry FIFO, each streamed entry written when TXD reports room, decoded with the stuffed bits removed and the CRC-15 residue checked, and the same frame received with `crca_ok` |
| `lane_alien_uart` | NRZ ENDMODE 0, one word per unit: two UART frames received as two 8-bit entries, and a frame sent and received with MSB = 1 (top bit first) |
| `lane_newregs` | 1.5 register fields: HUNT's AVG/RSPH/WLO/WHI, TIMES' SE0LEN, WIN's window edges, CRCCFG and the `rx_sel` route, read back with only their named bits stored; the AVG window applied on the phase the accumulator reaches |
| `lane_se0len` | SE0LEN: the pair's level held while both lines are low for SE0LEN clocks or more, and a crossover held that long ending the unit; the end event's reply and the entry's flags |
| `lane_se0len_extra` | SE0LEN tails: the end count across crossovers inside a unit, a tail too short flagged `err` and not answering, ACCEPT's length condition with SE0LEN's extra clock, and the reply's exact window |
| `lane_duplex` | DUPLEX: with DUPLEX 1 a start while receiving abandons nothing (the receiver keeps its unit), with DUPLEX 0 it does; `at_safe` through both |
| `lane_spi_word` | CLKIN target: a word driven bit by bit on the sample edges, its push at the word's completion visible in `ev`/STAT/RXD two clocks later (1.6), enabled while selected is low, and the end event's reply |
| `lane_spi_reply` | the four reply kinds over a CLKIN unit: the reply starts at TEND + DELAY + 1 with its first symbol at TEND + DELAY + 2 (1.6), the clock-wait holding a reply past its delay, REPLY_NEXT doing nothing at the first word, and the armed path with TXGO |
| `lane_spi_select` | the select line: a start waits for the select's fall and for the clock, the select rise stops the unit, flushes the RX FIFO, drops the owed reply and the waiting start but not a TXGO-scheduled one, and `at_safe` one clock behind the state (1.6) |
| `lane_spi_modes` | all four ENDMODEs over a CLKIN line, MSB 0 and 1: word boundaries, the unit's end, the action table run at the unit's last word only, and the entries' flags |
| `lane_spi_master` | CLKOUT: all four ENDMODEs as the clock's master (NRZ two-phase per bit, first half at CLKPOL), plus CLKOUT-only with no CLKIN; the master's own receive path stays off |
| `lane_avg` | part A: four 128-bit frames at 1/8-line rate through a preamble-locked AVG receiver (three start phases 0/1/2 and one with every edge jittered), their words and `crca_ok` checked; part B: the exact phase arithmetic made observable — a pause, a restart edge, a move edge, then the hunt pattern and the word — with the match stamp (TSTART) and the sixteenth bit's stamp (TEND) pinned to the clock, which a lane whose restart rule, 1/8 or 1/64 gain, 1/256 cut-down or phase wrap differs cannot match |

Reference decoding: 13 of the checks also *decode* the transmitted line and
verify the protocol content independently of the DUT (SYNC, the PID's
complement nibble, CRC5/CRC16/CRC-32/CRC-15 residues).  The expected reply
timing is `TEND + DELAY`, with `TEND` taken from the lane's own TSTAMP read,
and separately the 2 to 6.5 bit-time window from the end of the host's EOP.

### Spec points that needed a choice

1. **RXLEN for lane 0.**  Section 10 gives `RXLEN 15` for 10BASE-T but omits
   it for USB.  Taken as 15 (16-bit words), because the stated depths only
   hold "a whole low-speed packet with its SYNC out" (6 x 16 = 96 bits =
   SYNC + PID + DATA0 + 8 bytes + CRC16) and "an OUT token with its DATA
   packet in" (2 + 6 = 8 words); with 8-bit words those would need 12 and 14
   entries.

2. **Where DELAY is measured from.**  "After DELAY clocks the lane sends a
   reply", and the end event happens one clock after the end condition.  The
   delay is counted from the end event, so the first reply symbol appears
   `TEND + DELAY`; the tests allow +-4 and also require 2..6.5 bit times from
   the host packet.  Version 1.1 said the reply's SYNC starts 4.2 bit times
   after the host's EOP ends, which did not reconcile with DELAY 200 counted
   from the end event; 1.2 changes it to 3.1 bit times, and that now matches
   exactly: with DELAY 200 from the end event (4 clocks into the EOP) the
   first reply symbol is 124 clocks = 3.1 bit times after the SE0 ends.  The
   1.2 figure is what the model has always done.

3. **The hunt pattern's bit alignment.**  "The oldest bit in PATTERN's bit
   0" means the last PLEN+1 bits, oldest first, are compared with
   PATTERN[PLEN:0].  The first draft compared the low bits of the shift
   register and matched one bit early; the model now shifts the history and
   pattern down by 7-PLEN before masking, which for PLEN 0 compares the
   newest bit with PATTERN[0].

4. **Stuffing across the start pattern.**  The transmitter's run starts at 0
   at the start of its packet (SYNC included) while the receiver's starts at
   the unit's first bit (after the pattern).  The two agree only if no run of
   STUFF equal bits spans the boundary; every standard PID keeps the SYNC's
   trailing 1 from reaching six with the PID's leading bits, so this never
   shows in USB.  Noted, not worked around.

5. **`err` during the ENDMODE 2 quiet window.**  The receiver keeps sampling
   bits while the line is idle, and section 4's destuffing rule keeps
   applying to them.  With an idle level that continues a run (the CAN-like
   setting, idle 1, STUFFANY 1) the idle bits eventually look like a stuffed
   bit with the wrong value, so `err` sets on the last word even though the
   frame itself was received correctly.  The CAN check therefore verifies
   the data, `last` and `crca_ok` but leaves `err` free; the USB and 10BASE-T
   checks verify `err` = 0.

6. **Extra bits in an ENDMODE 2 unit.**  A unit ends QUIET ticks after the
   last edge, so it holds a few bits beyond the frame.  For 10BASE-T
   Manchester we see exactly one extra zero bit (the pair of idle halves);
   the CAN-like setting sees up to QUIET.  `crca_ok` is the value latched at
   the last multiple of 8, which is why the extra bits do not spoil it.  The
   received-word checks accept 0..8 extra bits and require them to equal the
   idle level.

7. **ENDMODE 0 is one word per unit.**  A UART frame's stop bit and the idle
   after it are outside the unit: the unit is RXLEN+1 bits and starts after
   the start bit (which is what the hunt pattern matches).  Followed exactly;
   `err` is not set by a non-multiple length in ENDMODE 0 (the spec's `err`
   clause names ENDMODE 1).

8. **Same-clock read/write for registers that do not store the write.**
   Section 2's rule ("a write's new value") is implemented for the storing
   registers and for RXD's post-pop head; TXD's free count, STAT's cleared
   flags and TXGO's busy/armed are *not* forwarded in the same clock, and no
   check reads and writes such a register in one clock.

9. **ACCEPT: which condition gates the reply.**  "If its CRC condition holds
   and its length is MBLEN+1 bits ... and the lane sends R[RSEL]"; "if the
   condition fails, nothing is stored and nothing is sent".  Read as: the CRC
   condition alone gates the reply, CRC and length together gate the store.
   The tests use a correct length, so they do not distinguish the readings.

10. **An awaited unit's TRIG.**  "Its own entry's action does not run" is
    taken to cover its `trig` pulse as well; the checks never set TRIG on a
    type that is awaited.

11. **A unit starting in the same clock as the end event.**  The await is
    created in the end event and the sample of that clock is processed after
    it, so such a unit would be taken as the awaited one.  Not exercised.

12. **at_safe during the four-clock receiver hold-off.**  The section 7
    conditions (hunting, not transmitting, no reply owed, not awaiting) are
    all true there, so `at_safe` rises one clock after the tail; the checks
    only assert it away from that boundary.

13. **BUSRESET gating.**  The spec does not say to gate the counter on the
    receiver being enabled, so it counts always (from the synchronised
    inputs).  With RESETLEN 38 a lane's own EOP (2 bit times) cannot reach
    152 clocks, so a lane cannot reset itself.

14. **`HAS_MBOX` = 0.**  MBOX0/MBOX1 read 0 and a MBOX1 write does not clear
    MBFULL; the ACCEPT store still exists but is unreadable.  The spec does
    not say what a mailbox-less lane should do with ACCEPT; lane 1 never
    uses it.

15. **RAW transmit.**  "Two bits per symbol" does not say what happens with
    an odd bit count or when the entry stream ends mid-pair.  The model sends
    pairs and enters the tail at the next pair boundary; RAW is not
    exercised (the spec notes RX does not support it).

16. **STUFF = 1 with STUFFANY = 1.**  As written, the run after a stuffed bit
    is already 1 = STUFF, so a literal reading would insert a stuffed bit
    after every bit.  The model only inserts after a *data* bit has reached
    STUFF; STUFF is 5 or 6 in every check.

17. **TXGO writes with several control bits.**  Version 1.1 says bits 18 and
    19 together replace an armed packet.  The model treats 17, 18 and 19 as
    operations (18 and 19 may combine) and starts a packet only when none of
    them is set, so "disarm and flush" does not also start an empty packet.
    A flush while transmitting is ignored and a scheduled start stays
    pending.

18. **TSTAMP when the unit ends on SE0.**  `TEND` is the clock of the end
    event, which is one clock after two synchronised clocks of SE0; the
    checks allow +-3 on both TSTAMP halves.

19. **Reading `UNIT` for long units.**  The length saturates at 4095 as
    stated; nothing else in the register is affected.

20. **Transmit timing (1.2).**  The model loads the transmit phase
    accumulator with RATE at every packet start (`tx_start_fifo` and
    `tx_start_word` clear it, and the block's one accumulator step turns that
    into RATE), so every symbol, the first included, lasts its whole period:
    the captures show `d0` = 0 and packets exactly `n x period` clocks long.
    `tx_oe` rises with the first symbol and falls when the last symbol's
    period ends.  The suite's packet windows already assumed the first symbol
    on the clock after the start (the W strobe of the TXGO write, the clock
    after the TXGO cycle match, and the clock after an owed reply's DELAY), and
    they are unchanged; the capture analyser still accepts a short first
    symbol, so the checks do not enforce the new sentence.

21. **When an entry leaves the TX FIFO (1.2).**  An entry leaves the FIFO
    when its first symbol is sent, so TXD's free count and TXOVF follow from
    that.  The model already popped the next entry in the clock that drives
    its first symbol; what differed from the RTL was the *drain rate* (the
    free-running first symbol made our packets up to one period shorter), which
    item 20 fixed.  `lane_alien_can` no longer streams on a fixed schedule:
    `tests/tb_lane.v` gains a `P` command that queues a TXD write and issues it
    as soon as a poll of TXD reports room, which is how firmware streams a
    long packet through the two-entry lane-1 FIFO.  Fixed-time streaming is
    what made that check depend on the exact drain phase.

22. **Bits outside a register's fields (1.2).**  Section 9 now says such bits
    are not stored and read 0.  The model masks every write with the register's
    field mask (CFG 0x0000ffff, RATE 0x00ffffff, HUNT 0x0fffffff, TAIL
    0x000fffff, TIMES 0x03ffffff, WIN 0x007f0fff - bits 15:12 are a hole -
    PULSE 0x007fffff, CRCCFG 0x001f3f7f - bits 7 and 15:14 are holes - MATCH0
    and MATCH1 and CARE1 0x00ffffff, CARE0 0x1fffffff; CRCA_POLY, CRCA_RES,
    CRCB, REPLY and ACT0-7 are full words).  `lane_bus` had written 1s into
    CRCCFG's bits 14-15; it now writes 0x00013127, only in-field bits, so the
    check does not depend on the RTL's masking and the rule itself is not
    exercised (the suite writes nothing outside a field).

23. **at_safe and a scheduled start (1.3).**  `at_safe` also requires
    `!start_pending`, the flag a TXGO write with bit 16 sets until its cycle
    matches.  The check `lane_sched_safe` sees `at_safe` low from the clock
    after that write (the register is one clock behind the condition) until
    the packet's tail has gone, and high with the same packet only armed -
    also while parked, which is the spec's reason for excluding an armed
    packet.

24. **FULL = 0 (1.4).**  The model gates the dropped pieces on the parameter:
    ACT0-7, MATCH1, CARE1, REPLY and CRCB ignore writes and read 0 (also CRCB
    inside the checker: `crcb_ok` never latches), TXGO bit 17 arms nothing,
    `arm_ok` is forced to 1, `crcb_ok` stays 0 in the FIFO entries and in
    UNIT, every push happens unless `parked` is set, and `trig` is
    `pat_ok && !stuff_err` at every unit end instead of the entry's TRIG
    condition.  Points the text leaves open: the mailbox is not in the list of
    dropped pieces, but with no ACCEPT action it is unreachable and lane 1 has
    `HAS_MBOX` = 0, so MBOX0/1 read 0 anyway (not exercised); TIMES' DELAY is
    still writable and simply unused; a unit whose push meets a full FIFO still
    sets OVERRUN; "TXGO bit 17 is ignored" is taken together with 1.2's "a write
    with any of bits 16-19 set starts nothing itself", so such a write does
    nothing at all.  The check `lane_full0` covers the read-backs, the arm bit,
    the FIFO path and the trig pulse; "ignore writes" is only observable through
    the read-back and through QUIET/TRIG no longer mattering, since the ACT
    entry that would have suppressed the push was ignored.

### Lane 1.5 / 1.6: readings the text left open

1. **AVG's error.**  1.6 corrected section 3's wording: the phase the
   accumulator reaches in that clock is cut down to a whole number of 1/256
   symbols *before* RSPH/16 is subtracted from it; the difference is taken
   modulo 1 into [-1/2, 1/2) and the phase moves by exactly 1/8 (hunting)
   or 1/64 (in a unit) of it.  The first model truncated the *error*
   toward zero instead, which differs by 1/256 whenever the error is
   positive and not exact; the model and the check now follow the
   corrected text.  The reached phase itself (uncut) is what then moves.
2. **When a pushed entry shows.**  1.6: an entry pushed at a unit's end
   shows in `ev`, STAT and the RXD gate two clocks after the push; the
   count that drives them is registered.
3. **When a reply starts.**  1.6: a reply asked at the end event starts at
   E + DELAY + 1 and its first symbol is on the line at E + DELAY + 2; the
   suite's windows are exact to the clock.
4. **Equal halves inside a unit.**  1.6: the Manchester pairing shift
   applies to a pair with equal halves inside a unit too (an idle line's
   equal halves add no bit, as 1.4 said).
5. **`at_safe` one clock behind.**  1.6: the state is registered, so
   `at_safe` follows the conditions one clock behind; a start waiting for
   the clock (or a reply whose delay has run out but which waits for the
   clock) keeps it low.
6. **The clock-wait's value.**  A start or reply waiting for the clock
   uses the pre-update synchronised `rx_b`/`rx_sel`: a raw drive change at
   cycle c is seen at stamp c + 2, the same value the receiver samples.
7. **The select-wait.**  A start's select-wait is gated on CLKIN &&
   !CLKOUT only: a CLKOUT master does not wait.
8. **What the select rise drops.**  The CLKIN select-rise FIFO flush drops
   the owed reply and the clock-waiting start, but not a TXGO-scheduled
   start (`start_pending`).
9. **The unit's first and last words.**  A bit received in the same clock
   as the select rise counts, and a word completing in that clock is the
   unit's last word; REPLY_NEXT at the first word does not change
   ENDED/UNIT.
10. **CLKOUT with CODE ≠ 1.**  Ignored: the spec ties CLKOUT to CODE 1.
11. **LANEIN's upper bits.**  Bits 31:24 are not stored (the register's
    fields are [23:0]).

Two model bugs the suite's own round found, both fixed:

- ACCEPT's reply was gated only on the CRC condition, not on the
  MBLEN + 1 (+ 2 with SE0LEN) length; section 6 says "if the condition
  fails, nothing is stored and nothing is sent".
- `se0_cnt` was not reset while inside a unit with the lines not both low,
  so separate crossovers could add up toward one end; fixed by
  restructuring the end rule (a 1.4 latent bug, surfaced by
  `lane_se0len`).

### Planted bugs (negative controls)

The 1.5/1.6 round plants one bug per rule into a copy of `model/` and runs
the whole suite against it; every plant is caught:

| plant | rule broken | caught by |
|---|---|---|
| newregs_avg | HUNT's AVG field not stored | lane_newregs |
| newregs_se0len | TIMES' SE0LEN field not stored | lane_newregs |
| newregs_win | WIN's window-edge fields not stored | lane_newregs |
| se0len_hold | the pair's level not held under SE0LEN | lane_se0len |
| se0len_end | the SE0LEN crossover-end threshold ignored | lane_se0len |
| se0len_err | a short SE0LEN tail not flagged `err` | lane_se0len_extra |
| se0len_accept | ACCEPT's reply not gated on length | lane_se0len_extra |
| duplex_abandon | with DUPLEX 1 a start abandons the receiver | lane_duplex, lane_spi_master, lane_spi_select |
| clkin_rxedge | CLKIN: the sample taken on the wrong edge | lane_spi_word, lane_spi_reply, lane_spi_select, lane_spi_modes |
| clkin_txedge | CLKIN: the drive taken on the sample edge, not the return edge | lane_spi_reply |
| startwait_clock | the start's clock-wait dropped | lane_spi_select |
| startwait_select | the start's select-wait dropped | lane_spi_select |
| selrise_stop | the select rise does not stop the unit | lane_spi_select |
| selrise_flush | the select rise does not flush the RX FIFO | lane_spi_select |
| push_timing | the word's push one clock early | lane_spi_word, lane_spi_modes, lane_spi_master |
| action_at_end | the action taken only at the end event, not the last word | lane_spi_modes, lane_spi_reply |
| sel_level_start | a start accepted whenever selected is low | lane_spi_word |
| selrise_last | the select rise's push of the unit's last word dropped | lane_spi_word |
| action_every_word | the action table asked at every word, not the unit's last | lane_spi_modes, lane_spi_reply |
| avg_restart | every in-window edge restarts the phase | lane_avg |
| avg_gain | the hunting move 1/2 of the error, not 1/8 | lane_avg |
| avg_floor | the reached phase not cut down to 1/256 first | lane_avg |
| avg_gain_unit | the in-unit move 1/16 of the error, not 1/64 | lane_avg |
| avg_wrap | the phase not wrapped at the tick | 14 checks, incl. lane_avg |
| clkout_halves | CLKOUT's second half at the wrong level | lane_spi_master |
| clkout_idle | CLKOUT's level driven while not transmitting | lane_spi_master |
| atsafe_wait | `at_safe` ignores a start waiting for the clock | lane_spi_select |
| pins_selroute | LANEIN's select-route fields swapped | pins_lanein |
| pins_lanedir | a lane's `uio` OD-0 pin ignores DIR | pins_lanedir |

`action_every_word` is the chip's own bug at commit 690bfa2: the action
table was asked again at the second word with RXLEN 7.  The suite runs the
whole round in under three minutes; the harness holds the 28 plants as
one-line string replacements over `model/`.

### Test infrastructure notes (lane)

- `tests/gen_lane_checks.py` writes, per check, `<name>.stim` (bus and line
  commands), `<name>.exp` (expected packets, decoded content, levels, pulses,
  delay and FIFO expectations) and `<name>.win` (the capture window, used by
  the 16 ms pulse check).  `tests/tb_lane.v` applies the commands one clock
  at a time and dumps a per-cycle capture of both lanes plus every register
  read; `tests/check_lane.py` decodes the capture and prints the PASS/FAIL
  line, combining the testbench's bus-read tally with its own checks.
- All line timing is generated from the spec's rates: 40 clocks per
  low-speed USB bit (`RATE` 419430) and 3 clocks per 10BASE-T half-bit
  (`RATE` 5592405).  The 16 ms link-pulse check simulates 960000 clocks and
  captures only around the pulse.
- Lane 1's FIFOs are two deep as the stub says, so its checks stream the
  TX FIFO one entry every 96 clocks and poll RXD every 6 clocks while a
  frame arrives; lane 0's eight-deep RX FIFO lets one frame be read back
  entry by entry.
- `tests/tb_lane.v` also has a `P` command: it queues a write and the
  testbench issues it as soon as a read of TXD (0x18) reports a free entry,
  which is how the CAN-like check streams its frame.
- Negative controls from the earlier rounds, all caught: a DELAY changed by
  10, a CRC polynomial bit flipped, the hunt shift reversed, the stuffing
  threshold off by one, the mailbox byte order or word order changed, a STAT
  bit misplaced, `at_safe` forced high, Manchester halves swapped, the bus
  reset removed, the RXD pop removed, QUIET ignored, TXOVF or OVERRUN
  suppressed, the quiet end rule disabled, the link pulse width or period off
  by one, the pulse disabled while parked, the armed reply not using up the
  arm, the parked RSEL ignored, TXGO's flush removed, ENDMODE 1 counting
  three clocks, and the MSB transmit order ignored.  The 1.5/1.6 round's
  28 plants are tabulated above.

## fermata_pins

The pins contract is `specs/pins.md`, version 1.3 (1.3 adds the 24-bit LANEIN
register with its reset routing and both lanes' select routes, and the rule
that a lane-sourced `uio` pin with OD 0 drives when its lane's `tx_oe` is 1
or DIR is 1; 1.2 reserves SRC 5-7, SAFE 3 and edge code 0 and says the halt
waits for the bound).  `model/fermata_pins.v` is this repo's implementation,
written from the spec; `tests/tb_pins.v` instantiates it with the exact
ports of `stubs/fermata_pins.v` and is self-checking: one named check per
simulation (`+NAME=<check>`), one PASS or FAIL line (at most 20 FAIL lines
then a count).  The table below names the checks; `run.sh` adds all twelve
to its total (46 checks with the RVC, CRC and lane suites).

### What the suite checks

| check | content |
|---|---|
| `pins_reset` | every register's reset value (OUT, IN, OWN with `res_safe` = F, LANEIN = 0x4398, EVSTAT, EV0-EV5, PIN0-PIN15), the reset pins (`uo` 0, `uio_oe` 0), `l_parked`, `res_safe`, and IN following the pads |
| `pins_bus` | per-hart OUT addressed by `hart`/`rhart`; only the named fields stored; the bus rule (a W write visible to an X read of the same word in the same clock, OUT only to the same hart); IN read-only; OWN read-only `res_safe` bits and its holes; LANEIN, EV and PIN masks; PIN7 reads 0 and ignores writes |
| `pins_src` | every SRC 0-4 with OD 0 and 1 on a `uo` and a `uio` pin; firmware DIR; each lane signal and each lane's `tx_oe`; a `uo` open-drain pin driving 1 when released |
| `pins_open_drain` | the OR of all four harts' OUT pulls on a `uo` and a `uio` pin, releasing one hart at a time; the two pins independent; a lane-sourced OD pin takes no OUT pull |
| `pins_i2c` | a two-hart I2C conversation on `uio[0]` (SCL) and `uio[1]` (SDA) with an external pull-up in the testbench: START, eight bits, a slave ACK, STOP, both harts pulling SDA, and IN reading the pads back |
| `pins_park` | PARK 0/1/3 on `uo` push-pull and `uio` push-pull, PARK 1/2/3 on `uo` open-drain, PARK 0-3 on `uio` open-drain, halting and resuming; release on a `uo` OD pin showing 1 unless another hart pulls; lane pins with PARK 1/2/3 following the lane (PARK ignored); hold-low waiting for the read-low, already-low at halt, and re-arming after resume; an owner that is not enabled; other harts' pulls while the owner is parked |
| `pins_safe` | SAFE 0/1/2 (including a `uo` pin reading its own output), lane `at_safe`, several pins and a lane for one hart, a hart owning nothing, `res_safe`'s register latency, its OWN read bits, and `l_parked` for each lane |
| `pins_lanein` | 1.3: the 24-bit LANEIN register (reset `0x5D4398`, bits 31:24 not stored), the reset routing selects on `uio[5]`/`ui[5]`, every pin 0-15 routed to each of lane 0's `rx_a`/`rx_b` and lane 1's `rx_a`/`rx_b`, both lanes' `rx_sel` routes, and changes on the raw pads |
| `pins_lanedir` | 1.3: a lane-sourced `uio` pin with OD 0 drives when its lane's `tx_oe` is 1 or DIR is 1, idle and transmitting, DIR 0 and 1, OD 1 ignoring DIR, and `uo` push-pull pins ignoring DIR |
| `pins_events` | all six slots on rising, falling and either edges, with qualifiers at both levels; all six firing in one clock; the one-clock `ev_pulse`; sticky EVSTAT and write-1-to-clear (whole and partial); edge 0 off; an I2C START (SDA falling while SCL is high) on the `uio` bus |
| `pins_reserved` | SRC 5/6/7 act as SRC 0 on `uo` and `uio` pins, push-pull and open-drain, with the lanes driving a different level; SAFE 3 never safe for its owner on a `uo` output and a `uio` input, low and high, while a hart owning nothing stays 1; edge code 0 never pulses or sets EVSTAT on `ui` and `uio` pad changes, qualifier off and on (both levels) |
| `pins_sync` | the two-flop input synchroniser through IN and its effect on the events, the output flop on `uo_out`/`uio_out`/`uio_oe`, and the register latencies of `res_safe` from `l_at_safe`, a `uo` pin and a `uio` pin |

### Latencies used by the model

Section 1 says inputs pass through two flops and every output and output
enable leaves through a flop.  The model reads that as:

- a raw pad change is first sampled by `sync1` at the next clock edge,
  reaches `sync2` one edge later, and is therefore what IN, the event edge
  detectors and the SAFE conditions see from the following edge;
- IN's `rdata` is registered, so a read of IN shows the synchronised value
  one edge after the synchroniser (three edges from a pad change made just
  before a clock);
- an event pulse is one flop behind `sync2` (three edges from the pad);
- `res_safe` is registered: it follows `l_at_safe` one edge later, a `uio`
  pad three edges later (two sync flops plus its own), and a `uo` output two
  edges later (the output flop plus its own);
- the pin output and `uio_oe` are one edge behind the registers that feed
  them, so a W write to OUT or PIN reaches the pin one full clock after the
  W edge; a lane input reaches a pin one edge later;
- PARK 2's hold is applied by the output flop: with a synchronised pad it
  reaches the pad three edges after the pad first reads low (two synchroniser
  flops, then the output flop), and at the halt edge if the pin already
  reads low.  A `uo` pin has no synchronised input; its own output register
  is what it reads;
- `l_rx_a`/`l_rx_b` and `l_parked` are combinational (the lanes synchronise
  their own inputs).

### Spec points that needed a choice

1. **SRC 5-7.**  Version 1.2 reserves 5-7 and makes them act as 0
   (firmware); the model already did.  `pins_reserved` checks 5, 6 and 7
   against SRC 0 on `uo` and `uio` pins, push-pull and open-drain, with the
   lanes driving a different level.  The SRC field still stores and reads
   back 5-7; "act as 0" is read as the output behavior.

2. **SAFE 3.**  Version 1.2 reserves 3 as never safe; the model already
   returned 0.  `pins_reserved` drives a `uo` output and a `uio` input low
   and high with SAFE 3 for their owners and checks `res_safe` stays 0; a
   hart owning nothing stays 1.  The 1.2 sentence "the halt then waits for
   the bound" is core behavior outside this block.

3. **Edge code 0.**  Version 1.2 labels 0 off; the model already produced no
   event.  `pins_reserved` toggles a `ui` pad without a qualifier and a
   `uio` pad with the qualifier on (high and low) and off, and checks
   `ev_pulse` and EVSTAT stay 0.

4. **DIR and lane sources.**  A firmware push-pull `uio` pin drives when
   DIR = 1.  A lane push-pull `uio` pin drives when that lane's `tx_oe` is 1
   and DIR is ignored, as section 3 says.  A `uo` pin always drives the lane
   level, even while `tx_oe` = 0.

5. **Lane pins and PARK.**  Version 1.1 settles this: a lane pin (SRC 1-4)
   always follows its lane, whose own park rules handle the halt, and its
   PARK field is ignored; the PARK table applies only to firmware pins.  The
   model has no park path for SRC 1-4 and keeps `low_hold` firmware-only.
   The lane's `l_parked` is still from OWN and the lane's owner hart; the
   pin's owner field does not affect it.

6. **Push-pull `uio` with DIR = 0 and a park rule.**  Keep, hold and
   hold-low leave DIR as the output enable (so the pin remains an input);
   release stops driving.  Version 1.1 does not say whether hold/hold-low
   should override DIR; the model keeps DIR, and the checks exercise only
   DIR = 1 for hold/hold-low.

7. **PARK 2's latency and read-low.**  Version 1.1 states it: the pin reads
   low through its synchronised input, the hold reaches the pad through the
   output flop three clocks after the pad first reads low, and it holds at
   once if the pin already reads low when the owner halts.  The model and
   checks match for `uio` pins.  Remaining ambiguity: a `uo` pin has no
   synchronised input (section 3 says it reads its own output), so the model
   uses its registered output and holds at the halt edge; and a push-pull
   `uio` with DIR = 0 cannot "drive low", so the model leaves OE = 0 (item
   6).  The latch clears when the owner resumes or the park mode changes, so
   a later halt waits for a new low; 1.1 says "until the owner resumes" and
   does not discuss a live PARK change.

8. **PARK 3 (release).**  Version 1.1 settles it: on an open-drain pin
   release means no pull; a `uo` pin cannot release, so it shows 1 unless
   another hart pulls; "a `uo` pin drives PL" applies to push-pull pins
   only.  The model uses `~pull` for a `uo` OD release and PL for a `uo`
   push-pull release.  A `uio` open-drain pin is simply released; a
   push-pull `uio` pin stops driving.

9. **`uio_out` when `uio_oe` = 0.**  The spec does not define the value.
   The model carries the intended level (and 1 for a released open-drain
   pin).  Only `uio_oe` is checked for a released `uio` pin; the `uo` level
   is checked because a `uo` pin has no enable.

10. **Read-data bypass.**  A W write is forwarded to an X read of the same
    word; for OUT the writing hart must equal `rhart`.  A write to IN is
    ignored.  Other reads see the pre-edge registers (so OWN's `res_safe`
    bits are the previous register value, and a same-clock EVSTAT read after
    a write-1-to-clear shows the cleared bits but not an event that fires in
    that clock).  In the EVSTAT register itself the event wins over the
    clear.

11. **`l_parked`.**  Section 4 gives no register; the stub's output is a
    wire.  The model makes it combinational from OWN's enable/hart and
    `halted`, so a halt shows without a clock edge.

12. **`res_safe`.**  Registered, reset to F (a hart that owns nothing is
    safe).  Only enabled owners count, and neither `halted` nor a park mode
    changes the condition.

13. **PIN7.**  PIN7 reads 0 and ignores writes; OUT bit 7 (uo[7], TDO) is
    not stored.  Bits outside a register's named fields read 0 (the spec's
    tables imply it; unlike `specs/lane.md` 1.2 it is not stated in so many
    words).  Words 0x0b-0x0f are not registers in the table and are not
    checked.

14. **Open-drain OR.**  A firmware open-drain pin pulls when any hart's OUT
    bit p is 1, including harts that are halted or own nothing.  Only
    SRC 0 pins take OUT pulls; a lane-sourced open-drain pin pulls only from
    its lane.

15. **The `uio` pads' inputs.**  They stay live while the block drives, so
    IN, SAFE and hold-low read the pad, not the driven value.  The
    testbench models the bus as external pull-ups and external low drivers
    over the block's `uio_oe`/`uio_out`.

16. **Qualifier timing.**  The qualifier pin is synchronised like the event
    pin, and both are compared at the same `sync2`/`sync2_d` edge.

17. **Event pin 7.**  A slot may select pin 7, whose input is ui[7]; the
    PIN7 configuration register is still 0 and not writable.

18. **`res_safe` and OWN layout.**  `res_safe` is bits [11:8]; lane 0's
    owner is [2:0], lane 1's [6:4], and bits 3 and 7 are holes.

19. **`ext_trig` and `pe.wait`.**  Section 5 routes the six pulses and the
    lanes' `trig`/`ev` into the core, but those signals are not ports of
    `fermata_pins` (the stub has none).  The suite checks the six pulses and
    EVSTAT only.

20. **Reset.**  The spec does not name the reset style; the model uses an
    asynchronous active-low reset, as the lane does, and resets the output
    regs to 0.

### Test infrastructure notes (pins)

- `tests/tb_pins.v` is self-checking and has no vector generator.  The
  `uio` bus is `uio_pu & ~uio_ext & ~(uio_oe & ~uio_out)`: `uio_pu` is the
  external pull-up (default all ones) and `uio_ext` an external open-drain
  pull (used to drive a pad low from outside).
- `./run.sh [rtl_dir]` compiles only `rtl_dir/fermata_pins.v` plus the three
  earlier modules, and runs the ten checks one simulation at a time under
  the same CPU cap.  The testbench's `$finish` line is filtered; only
  PASS/FAIL lines are printed.
- Negative controls run during development, each caught: swapping SRC 1 and
  SRC 2 (`pins_src`); removing the other-hart OR (`pins_open_drain`);
  making PARK 2 engage while the pin is high (`pins_park`); swapping the
  rising and falling edge codes (`pins_events`); dropping the pin SAFE
  conditions (`pins_safe`); collapsing the input synchroniser to one flop
  (`pins_sync`); making PIN7 writable (`pins_bus`); driving `l_parked` from
  the wrong lane (`pins_safe`); removing the same-clock read bypass
  (`pins_bus`); treating SRC 5-7 as a lane, SAFE 3 as safe, and edge code 0
  as a rising edge (`pins_reserved`).

## Test infrastructure notes

- `tests/gen_lane_checks.py` writes the lane scenarios (see the lane section
  below); `tests/gen_rvc_vectors.py` writes `vec_rvc_all.txt`, `vec_rvc_pass.txt`,
  `vec_rvc_llvm.txt` and `llvm_disagreements.txt`;
  `tests/gen_crc_vectors.py` writes `vec_crc_random.txt` and
  `vec_crc_check_{8,4,2,1}.txt`.  Both use fixed seeds, so runs reproduce the
  same vectors.  `tests/vectors/` and `tests/build/` are generated and not
  committed.
- `run.sh [rtl_dir]` compiles only `rtl_dir/fermata_rvc.v`,
  `rtl_dir/fermata_crc.v`, `rtl_dir/fermata_lane.v` and
  `rtl_dir/fermata_pins.v` (never a wildcard), so extra Verilog files in
  that directory cannot affect the build; this was checked with a
  deliberately broken extra file.
- `run.sh` prints only `PASS`/`FAIL` lines and the final `SUMMARY
  <passed>/<total>`.  Detailed failures are capped at 20 lines per check
  followed by a count line.  Simulations run one at a time, CPU-capped with
  `systemd-run --user --scope -p CPUQuota=50%` when available.
- Negative controls run during development: the empty `stubs/` fail all
  checks; a one-line change in the CRC `nsel` select fails exactly
  `crc_random` and `crc_catalogue_4step`; changing C.JAL's link register
  fails exactly the two RVC expansion checks.  The suite is therefore not
  vacuous.

## ACT4 architecture tests (RV32EC)

Built from `riscv-arch-test` commit `1c3e9f2a89e103eeed0a3e6ba1bc699f100fd481`
with clang 23.1.3, Sail 0.16 and riscv-unified-db 0.1.18.  The DUT
configuration is `arch/config/fermata/`; `arch/build.sh` regenerates the
CSV-driven tests, compiles 64 self-checking ELFs into `arch/elfs/`, and
`arch/check_ref.sh` proves all 64 on Sail.  `arch/MANIFEST.md` lists every
ELF with its code/data size, the one selected test left out for memory
(`rv32e/E/E-jal-00.S`, about 123 KiB of `.text.rvtest`), and the 2,109 test
sources the UDB configuration does not select.

### Spec points that needed a choice

1. **`fence.tso` and reserved `fence` encodings.**  `specs/isa.md` section 2
   says `fence` and `fence.i` are no-ops, but does not say whether
   `fence.tso` (`fm = 1000`, `pred = succ = RW`) or reserved `fm` values are
   accepted.  ACT's `E-fence-00` uses them and passes on Sail with every
   fence treated as a no-op, so the ELF is included.  If the DUT traps on
   those encodings the test halts on an illegal instruction, because there
   is no trap handler.

2. **No trap handler.**  Section 1 makes every fault, `ecall` or `ebreak`
   halt the hart with `dcsr.cause = 7`; the debugger is the handler.
   `STANDARD_SM_SUPPORTED` is therefore deliberately undefined, so the
   framework emits no `mtvec`/`mepc`/`mcause` prolog.  All tests that expect
   to trap (all of `priv/`, `Zicsr`, illegal-instruction tests) are left
   out.

3. **Missing CSRs are illegal.**  Section 3 makes a write to a missing or
   read-only CSR illegal.  The standard `Zicsr` suite writes `mscratch`,
   `mtvec`, `mepc`, `mcause` and `mtval`, none of which exist, so it cannot
   run.  `mstatus` writes are ignored by the spec and cannot be tested by
   the standard boot prolog either.

4. **Misaligned cause.**  Sections 1 and 4 say misaligned loads/stores fault
   and halt the hart, but do not name the `dcsr.cause` or say whether the
   address is reported (there is no `mtval`).  Sail is configured with an
   alignment exception; no selected test performs a misaligned access.

5. **Instruction SRAM protection.**  Section 4 says loads/stores to the
   instruction SRAM fault.  Sail 0.16 rejects a `MainMemory` region that is
   not readable and writable, so `sail.json` marks `0x0001_0000` r/w too.
   No selected test accesses it with a load or store; this is a reference
   model limitation, not a DUT model.

6. **Memory sizes.**  Section 4 gives 4 KiB instruction and 2 KiB data SRAM
   on the chip.  The ACT ELFs use the simulation-only 64 KiB/64 KiB map;
   they fit that map, but not the chip's published sizes.  `E-jal-00` does
   not fit even 64 KiB.

7. **`misa.X`.**  Section 3 gives `misa = 0x4080_0014` (including X) but
   does not enumerate the custom instructions under X.  The UDB config sets
   `NON_STANDARD_EXTENSION_IMPLEMENTED` because `pe.wait`, `pe.crc` and
   `pe.safe` exist; ACT has no standard tests for them.

8. **`wfi`.**  Section 2 says `wfi` exists and is a no-op.  The UDB
   `WFI_FINITE`/`WFI_U_MODE` parameters describe standard WFI; both are
   false here.  No selected test uses `wfi`.

### Test infrastructure notes (ACT)

- UDB 0.1.18 has no E base-ISA extension definition (its only base integer
  extension is I).  `arch/config/fermata/udb/ext/E.yaml` is a UDB extension
  overlay named by `arch_overlay: fermata`; `arch/build.sh` copies it into
  the installed UDB custom-ISA path before running `act`.  Without it UDB
  reports no E extension and the framework selects no `rv32e` tests.
- The linker script uses two `MEMORY` regions: code at `0x0001_0000`
  (64 KiB) and data at `0x0000_0000` (64 KiB).  `.text.rvmodel` is placed
  after `.text.rvtest` in the instruction region, before the data sections.
  The RVMODEL expansion differs between the signature build (Sail HTIF) and
  the self-checking build (`ebreak`), but because it is in the other region
  it cannot move any test code or data; `.text.rvtest` and all data symbols
  keep identical addresses in both builds.
- `.text.rvtest` inherits a 4096- or 16384-byte alignment from `.p2align`
  directives inside the tests.  LLD warns that the section address
  (`0x0001_000c`) is not a multiple of that alignment; the padding is inside
  the section and the warning is expected (the ACT sample linker scripts do
  the same).
- `RVMODEL_IO_WRITE_STR` and `RVMODEL_IO_INIT` are empty.  No console output
  exists; PASS/FAIL is only the word at `0x0000_FFF0` plus the `ebreak`
  halt.  The FAIL path stores 0; it does not store a failing-check address
  at `0x0000_FFF4`.
- `RVMODEL_BOOT` clears `0x0000_FFF0` and `0x0000_FFF4` before the test so a
  test that traps mid-run leaves 0 (fail), not whatever the data SRAM held.
  `sail_macros.h` undefines `RVMODEL_BOOT` in the signature build, where the
  result word is not read.
- `arch/check_ref.sh` stops Sail with `--stop-at-pc` at each ELF's
  `fermata_halt_pass` label, confirms with `llvm-objdump` that the label is
  the `ebreak` instruction, then checks the `--dump-memory` image at offset
  `0xFFF0`.  Sail treats
  `ebreak` as a trap and with no handler enters a trap loop, so stopping at
  the label is how the reference run observes the result.
- Tests run one at a time under
  `systemd-run --user --scope -p CPUQuota=50%`; `build.sh` runs `act` with
  `--jobs 2`.
