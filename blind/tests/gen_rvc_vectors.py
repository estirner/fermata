#!/usr/bin/env python3
"""Generate RVC test vectors for model/fermata_rvc.v (specs/rvc.md).

Two independent expectation sources:

  manual   The expansion table of the RISC-V unprivileged manual, version
           20240411, chapter 26 (RVC), for RV32EC without floating point and
           without any Zc* extension.  This module implements that table
           directly, including the HINT and reserved rules.

  llvm-mc  LLVM 23 disassembles each compressed encoding with +c and names
           the instruction; this script then writes the base instruction
           named by the manual's expansion rule (e.g. c.mv rd, rs2 becomes
           add rd, x0, rs2) and assembles it with llvm-mc to obtain the
           32-bit encoding.  Where llvm-mc and the manual disagree, the
           manual wins (specs/rvc.md, last section) and the case is written
           to the report.

Outputs (in the directory given as argv[1], default tests/vectors):

  vec_rvc_all.txt       65536 lines: code upper_a upper_b expected_out illegal
                        for every 16-bit value, each with two random upper
                        halves; expected_out is don't-care when illegal.
  vec_rvc_llvm.txt      the same layout, restricted to compressed codes and
                        with llvm-mc's answers (manual overrides applied).
  vec_rvc_pass.txt      random 32-bit words with in[1:0] == 2'b11.
  llvm_disagreements.txt  every llvm-mc / manual disagreement.

All random data uses a fixed seed so the vectors are reproducible.
"""

import os
import random
import re
import subprocess
import sys

LLVM_MC = "llvm-mc"
SEED = 0x5EED_2026


def sext(value, bits):
    value &= (1 << bits) - 1
    if value >> (bits - 1):
        value -= 1 << bits
    return value


# ---------------------------------------------------------------------------
# 32-bit encoders
# ---------------------------------------------------------------------------

def enc_r(funct7, rs2, rs1, funct3, rd):
    return ((funct7 & 0x7f) << 25) | ((rs2 & 31) << 20) | ((rs1 & 31) << 15) | \
           ((funct3 & 7) << 12) | ((rd & 31) << 7) | 0x33


def enc_i(imm, rs1, funct3, rd, opcode):
    return ((imm & 0xfff) << 20) | ((rs1 & 31) << 15) | ((funct3 & 7) << 12) | \
           ((rd & 31) << 7) | (opcode & 0x7f)


def enc_s(imm, rs2, rs1, funct3):
    imm &= 0xfff
    return (((imm >> 5) & 0x7f) << 25) | ((rs2 & 31) << 20) | ((rs1 & 31) << 15) | \
           ((funct3 & 7) << 12) | ((imm & 0x1f) << 7) | 0x23


def enc_b(imm, rs2, rs1, funct3):
    imm &= 0x1fff
    return (((imm >> 12) & 1) << 31) | (((imm >> 5) & 0x3f) << 25) | \
           ((rs2 & 31) << 20) | ((rs1 & 31) << 15) | ((funct3 & 7) << 12) | \
           (((imm >> 1) & 0xf) << 8) | (((imm >> 11) & 1) << 7) | 0x63


def enc_j(imm, rd):
    imm &= 0x1fffff
    return (((imm >> 20) & 1) << 31) | (((imm >> 1) & 0x3ff) << 21) | \
           (((imm >> 11) & 1) << 20) | (((imm >> 12) & 0xff) << 12) | \
           ((rd & 31) << 7) | 0x6f


def enc_u(imm20, rd):
    return ((imm20 & 0xfffff) << 12) | ((rd & 31) << 7) | 0x37


ADDI = 0x13
ANDI = 0x13
SLLI = 0x13
SRLI = 0x13
SRAI = 0x13
LW = 0x03
SW = 0x23
JALR = 0x67
EBREAK = 0x00100073

R_F3 = {0: 0, 1: 4, 2: 6, 3: 7}          # c.sub / c.xor / c.or / c.and
R_F7 = {0: 0x20, 1: 0x00, 2: 0x00, 3: 0x00}


# ---------------------------------------------------------------------------
# Manual expansion (RV32C without F/D and without Zc*)
# ---------------------------------------------------------------------------

def expand_manual(x):
    """Return (illegal, out) for the compressed 16-bit word x."""
    op = x & 3
    f3 = (x >> 13) & 7
    rd = (x >> 7) & 31
    rs2 = (x >> 2) & 31
    rd_p = 8 + ((x >> 7) & 7)            # rd'/rs1' field, as a register number
    rs2_p = 8 + ((x >> 2) & 7)           # rd'/rs2' field, as a register number
    imm6 = sext(((x >> 12) & 1) << 5 | ((x >> 2) & 0x1f), 6)

    def cj_offset():
        raw = (((x >> 12) & 1) << 11) | (((x >> 8) & 1) << 10) | \
              (((x >> 9) & 3) << 8) | (((x >> 6) & 1) << 7) | \
              (((x >> 7) & 1) << 6) | (((x >> 2) & 1) << 5) | \
              (((x >> 11) & 1) << 4) | (((x >> 3) & 7) << 1)
        return sext(raw, 12)

    def cb_offset():
        raw = (((x >> 12) & 1) << 8) | (((x >> 5) & 3) << 6) | \
              (((x >> 2) & 1) << 5) | (((x >> 10) & 3) << 3) | \
              (((x >> 3) & 3) << 1)
        return sext(raw, 9)

    if op == 0b00:
        if f3 == 0b000:                                    # C.ADDI4SPN
            nzuimm = (((x >> 7) & 0xf) << 6) | (((x >> 11) & 3) << 4) | \
                     (((x >> 5) & 1) << 3) | (((x >> 6) & 1) << 2)
            if nzuimm == 0:
                return 1, 0
            return 0, enc_i(nzuimm, 2, 0b000, rs2_p, ADDI)
        if f3 == 0b010:                                    # C.LW
            uimm = (((x >> 5) & 1) << 6) | (((x >> 10) & 7) << 3) | \
                   (((x >> 6) & 1) << 2)
            return 0, enc_i(uimm, rd_p, 0b010, rs2_p, LW)
        if f3 == 0b110:                                    # C.SW
            uimm = (((x >> 5) & 1) << 6) | (((x >> 10) & 7) << 3) | \
                   (((x >> 6) & 1) << 2)
            return 0, enc_s(uimm, rs2_p, rd_p, 0b010)
        # 001 C.FLD, 011 C.FLW, 100 reserved, 101 C.FSD, 111 C.FSW:
        # floating point (absent) or reserved.
        return 1, 0

    if op == 0b01:
        if f3 == 0b000:                                    # C.NOP / C.ADDI
            return 0, enc_i(imm6, rd, 0b000, rd, ADDI)
        if f3 == 0b001:                                    # C.JAL (RV32)
            return 0, enc_j(cj_offset(), 1)
        if f3 == 0b010:                                    # C.LI
            return 0, enc_i(imm6, 0, 0b000, rd, ADDI)
        if f3 == 0b011:                                    # C.ADDI16SP / C.LUI
            imm_zero = (x & 0x107c) == 0                   # imm[5] and imm[4:0]
            if imm_zero:
                return 1, 0                                # reserved
            if rd == 2:
                imm = (((x >> 12) & 1) << 9) | (((x >> 3) & 3) << 7) | \
                      (((x >> 5) & 1) << 6) | (((x >> 2) & 1) << 5) | \
                      (((x >> 6) & 1) << 4)
                return 0, enc_i(sext(imm, 10), 2, 0b000, 2, ADDI)
            return 0, enc_u(imm6 & 0xfffff, rd)
        if f3 == 0b100:                                    # MISC-ALU
            funct2 = (x >> 10) & 3
            if funct2 == 0b00:                             # C.SRLI
                if (x >> 12) & 1:
                    return 1, 0                            # custom in RV32
                shamt = (x >> 2) & 0x1f
                return 0, enc_i(shamt, rd_p, 0b101, rd_p, SRLI)
            if funct2 == 0b01:                             # C.SRAI
                if (x >> 12) & 1:
                    return 1, 0                            # custom in RV32
                shamt = (x >> 2) & 0x1f
                return 0, enc_i(0x400 | shamt, rd_p, 0b101, rd_p, SRAI)
            if funct2 == 0b10:                             # C.ANDI
                return 0, enc_i(imm6, rd_p, 0b111, rd_p, ANDI)
            if (x >> 12) & 1:                              # RV64/128 or reserved
                return 1, 0
            kind = (x >> 5) & 3
            return 0, enc_r(R_F7[kind], rs2_p, rd_p, R_F3[kind], rd_p)
        if f3 == 0b101:                                    # C.J
            return 0, enc_j(cj_offset(), 0)
        if f3 == 0b110:                                    # C.BEQZ
            return 0, enc_b(cb_offset(), 0, rd_p, 0b000)
        if f3 == 0b111:                                    # C.BNEZ
            return 0, enc_b(cb_offset(), 0, rd_p, 0b001)
        raise AssertionError("unreachable")

    # op == 0b10
    if f3 == 0b000:                                        # C.SLLI
        if (x >> 12) & 1:
            return 1, 0                                    # custom in RV32
        shamt = (x >> 2) & 0x1f
        return 0, enc_i(shamt, rd, 0b001, rd, SLLI)
    if f3 == 0b010:                                        # C.LWSP
        if rd == 0:
            return 1, 0                                    # reserved
        uimm = (((x >> 2) & 3) << 6) | (((x >> 12) & 1) << 5) | \
               (((x >> 4) & 7) << 2)
        return 0, enc_i(uimm, 2, 0b010, rd, LW)
    if f3 == 0b100:                                        # C.JR/C.MV/C.EBREAK
        if ((x >> 12) & 1) == 0:
            if rs2 == 0:
                if rd == 0:
                    return 1, 0                            # C.JR rs1=x0 reserved
                return 0, enc_i(0, rd, 0b000, 0, JALR)     # C.JR
            return 0, enc_r(0, rs2, 0, 0b000, rd)          # C.MV
        if rs2 == 0:
            if rd == 0:
                return 0, EBREAK                           # C.EBREAK
            return 0, enc_i(0, rd, 0b000, 1, JALR)         # C.JALR
        return 0, enc_r(0, rs2, rd, 0b000, rd)             # C.ADD
    if f3 == 0b110:                                        # C.SWSP
        uimm = (((x >> 7) & 3) << 6) | (((x >> 9) & 0xf) << 2)
        return 0, enc_s(uimm, rs2, 2, 0b010)
    # 001 C.FLDSP, 011 C.FLWSP, 101 C.FSDSP, 111 C.FSWSP: floating point.
    return 1, 0


# ---------------------------------------------------------------------------
# llvm-mc oracle
# ---------------------------------------------------------------------------

def run_llvm_mc(args, stdin_text):
    proc = subprocess.run([LLVM_MC] + args, input=stdin_text,
                          capture_output=True, text=True)
    return proc


def disasm_to_base(line):
    """Turn one llvm-mc disassembly line into the manual's expansion text."""
    line = line.strip()
    if not line:
        return None
    m = re.match(r"(c\.[a-z0-9.]+)\s*(.*)$", line)
    if not m:
        raise ValueError("cannot parse disassembly: %r" % line)
    mnem, ops = m.group(1), m.group(2).strip()
    args = [a.strip() for a in ops.split(",")] if ops else []

    if mnem == "c.unimp":
        return None                       # all-zero word: illegal
    if mnem == "c.nop":
        imm = args[0] if args else "0"
        return "addi zero, zero, %s" % imm
    if mnem == "c.addi":
        return "addi %s, %s, %s" % (args[0], args[0], args[1])
    if mnem == "c.li":
        return "addi %s, zero, %s" % (args[0], args[1])
    if mnem == "c.lui":
        # llvm prints the sign-extended 20-bit immediate field (the value
        # loaded is that field << 12).
        imm20 = int(args[1], 0) & 0xfffff
        return "lui %s, 0x%05x" % (args[0], imm20)
    if mnem == "c.addi16sp":
        return "addi sp, sp, %s" % args[1]
    if mnem == "c.addi4spn":
        return "addi %s, sp, %s" % (args[0], args[2])
    if mnem in ("c.lw", "c.lwsp"):
        return "lw %s, %s" % (args[0], args[1])
    if mnem in ("c.sw", "c.swsp"):
        return "sw %s, %s" % (args[0], args[1])
    if mnem == "c.slli":
        return "slli %s, %s, %s" % (args[0], args[0], args[1])
    if mnem == "c.srli":
        return "srli %s, %s, %s" % (args[0], args[0], args[1])
    if mnem == "c.srai":
        return "srai %s, %s, %s" % (args[0], args[0], args[1])
    if mnem == "c.andi":
        return "andi %s, %s, %s" % (args[0], args[0], args[1])
    if mnem in ("c.sub", "c.xor", "c.or", "c.and"):
        return "%s %s, %s, %s" % (mnem[2:], args[0], args[0], args[1])
    if mnem == "c.j":
        return "jal zero, %s" % args[0]
    if mnem == "c.jal":
        return "jal ra, %s" % args[0]
    if mnem == "c.beqz":
        return "beq %s, zero, %s" % (args[0], args[1])
    if mnem == "c.bnez":
        return "bne %s, zero, %s" % (args[0], args[1])
    if mnem == "c.jr":
        return "jalr zero, 0(%s)" % args[0]
    if mnem == "c.jalr":
        return "jalr ra, 0(%s)" % args[0]
    if mnem == "c.mv":
        return "add %s, zero, %s" % (args[0], args[1])
    if mnem == "c.add":
        return "add %s, %s, %s" % (args[0], args[0], args[1])
    if mnem == "c.ebreak":
        return "ebreak"
    raise ValueError("unhandled compression mnemonic: %r (%r)" % (mnem, line))


def llvm_oracle(codes):
    """Return dict code -> (illegal, out) from llvm-mc.

    Legal verdict and 32-bit encoding both come from llvm-mc: the compressed
    disassembly is re-expanded to the base assembly text that the manual
    gives, and llvm-mc assembles that text.
    """
    payload = "".join("0x%02x 0x%02x\n" % (c & 0xff, c >> 8) for c in codes)
    dis = run_llvm_mc(["-triple=riscv32", "-mattr=+c", "-disassemble",
                       "-M", "no-aliases"], payload)
    if dis.returncode not in (0, 1):
        sys.exit("llvm-mc disassemble failed: %s" % dis.stderr)

    invalid = set()
    for line in dis.stderr.splitlines():
        m = re.match(r"<stdin>:(\d+):\d+: (?:warning|error):", line)
        if m:
            invalid.add(int(m.group(1)))
    out_lines = [l for l in dis.stdout.splitlines() if l.strip()]
    if len(out_lines) + len(invalid) != len(codes):
        sys.exit("disassembly mapping lost: %d outputs, %d invalid, %d inputs"
                 % (len(out_lines), len(invalid), len(codes)))

    result = {}
    base_texts = []
    index = 0
    for lineno, code in enumerate(codes, 1):
        if lineno in invalid:
            result[code] = (1, 0)
            continue
        text = disasm_to_base(out_lines[index])
        index += 1
        if text is None:
            result[code] = (1, 0)
        else:
            base_texts.append((code, text))

    # Assemble all expansions in one llvm-mc process.
    payload = "".join(text + "\n" for _, text in base_texts)
    asm = run_llvm_mc(["-triple=riscv32", "-show-encoding"], payload)
    if asm.returncode not in (0, 1):
        sys.exit("llvm-mc assemble failed: %s" % asm.stderr)
    asm_lines = [l for l in asm.stdout.splitlines() if l.strip()]
    if len(asm_lines) != len(base_texts):
        sys.exit("assembler mapping lost: %d outputs for %d inputs\n%s"
                 % (len(asm_lines), len(base_texts), asm.stderr))
    for (code, text), line in zip(base_texts, asm_lines):
        m = re.search(r"encoding: \[([^\]]*)\]", line)
        if not m:
            sys.exit("no encoding for %r: %r" % (text, line))
        byte_values = [int(b, 16) for b in re.findall(r"0x([0-9a-fA-F]+)",
                                                      m.group(1))]
        if len(byte_values) != 4:
            sys.exit("unexpected encoding length for %r: %r" % (text, line))
        word = sum(b << (8 * i) for i, b in enumerate(byte_values))
        result[code] = (0, word)
    return result


# ---------------------------------------------------------------------------

def main(argv):
    outdir = argv[1] if len(argv) > 1 else os.path.join(os.path.dirname(
        os.path.abspath(__file__)), "vectors")
    os.makedirs(outdir, exist_ok=True)
    rng = random.Random(SEED)

    codes = list(range(1 << 16))
    compressed_codes = [c for c in codes if (c & 3) != 3]
    manual = {c: expand_manual(c) for c in compressed_codes}

    # All 16-bit values, two random upper halves each.
    with open(os.path.join(outdir, "vec_rvc_all.txt"), "w") as f:
        for code in codes:
            upper_a = rng.getrandbits(16)
            upper_b = rng.getrandbits(16)
            if (code & 3) == 3:
                # 32-bit pass-through: expected out depends on the upper half,
                # so the testbench checks out == {upper, code} itself.
                f.write("%04x %04x %04x %08x %d\n"
                        % (code, upper_a, upper_b, 0, 0))
            else:
                illegal, out = manual[code]
                f.write("%04x %04x %04x %08x %d\n"
                        % (code, upper_a, upper_b, out, illegal))

    # Random 32-bit words that are not compressed.
    words = []
    for _ in range(10000):
        words.append(rng.getrandbits(32) | 3)
    words += [0x00000003, 0xffffffff, 0xffffff03, 0x00100073, 0x00000013]
    with open(os.path.join(outdir, "vec_rvc_pass.txt"), "w") as f:
        for word in words:
            f.write("%08x\n" % word)

    # llvm-mc oracle over every compressed encoding.
    oracle = llvm_oracle(compressed_codes)
    disagreements = []
    with open(os.path.join(outdir, "vec_rvc_llvm.txt"), "w") as f:
        for code in compressed_codes:
            m_illegal, m_out = manual[code]
            l_illegal, l_out = oracle[code]
            if l_illegal or m_illegal:
                agree = (l_illegal == m_illegal)
            else:
                agree = (l_out == m_out)
            if not agree:
                disagreements.append((code, (m_illegal, m_out),
                                      (l_illegal, l_out)))
            # Manual wins on disagreement.
            illegal, out = manual[code]
            upper_a = rng.getrandbits(16)
            upper_b = rng.getrandbits(16)
            f.write("%04x %04x %04x %08x %d\n"
                    % (code, upper_a, upper_b, out, illegal))

    with open(os.path.join(outdir, "llvm_disagreements.txt"), "w") as f:
        f.write("# code manual(illegal,out) llvm(illegal,out)\n")
        for code, man, llv in disagreements:
            f.write("%04x %d %08x %d %08x\n"
                    % (code, man[0], man[1], llv[0], llv[1]))
    print("rvc vectors: %d all, %d compressed, %d llvm/manual disagreements"
          % (len(codes), len(compressed_codes), len(disagreements)))


if __name__ == "__main__":
    main(sys.argv)
