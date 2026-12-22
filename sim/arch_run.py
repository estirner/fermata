"""The RISC-V architecture tests on the RTL: every self-checking ACT4 ELF
built in fermata-verif (arch/build.sh, proven there on Sail) runs on
sim/tb_arch.v, the chip with 64 KB SRAMs (FERMATA_ARCH_MEM), and passes when
it halts with 1 at data address 0xfff0.

usage: .venv/bin/python sim/arch_run.py [elf_dir] [-k pattern]
Writes sim/arch/results.txt.
"""
import argparse
import glob
import os
import struct
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIM = os.path.join(ROOT, 'sim')
sys.path.insert(0, SIM)
from run import FERMATA, SRAM, fetch_sram_models  # noqa: E402

BUILD = os.path.join(SIM, 'sim_build', 'arch')
OUT = os.path.join(SIM, 'arch')
IMEM, DMEM = 0x10000, 0x10000          # 64 KB each


def hex_images(elf, d):
    data = open(elf, 'rb').read()
    assert data[:4] == b'\x7fELF' and data[4] == 1, elf
    phoff, = struct.unpack_from('<I', data, 28)
    phentsize, phnum = struct.unpack_from('<HH', data, 42)
    imem, dmem = bytearray(IMEM), bytearray(DMEM)
    for i in range(phnum):
        p_type, p_offset, _, p_paddr, p_filesz, _, _, _ = struct.unpack_from('<8I', data, phoff + i * phentsize)
        if p_type != 1 or p_filesz == 0:
            continue
        seg = data[p_offset:p_offset + p_filesz]
        if 0x10000 <= p_paddr and p_paddr + len(seg) <= 0x10000 + IMEM:
            imem[p_paddr - 0x10000:p_paddr - 0x10000 + len(seg)] = seg
        elif p_paddr + len(seg) <= DMEM:
            dmem[p_paddr:p_paddr + len(seg)] = seg
        else:
            raise ValueError(f'{elf}: segment at {p_paddr:#x} ({len(seg)} bytes) is outside both SRAMs')
    with open(f'{d}/imem_even.hex', 'w') as e, open(f'{d}/imem_odd.hex', 'w') as o:
        for w in range(IMEM // 4):
            e.write(f'{imem[4 * w] | imem[4 * w + 1] << 8:04x}\n')
            o.write(f'{imem[4 * w + 2] | imem[4 * w + 3] << 8:04x}\n')
    with open(f'{d}/dmem.hex', 'w') as f:
        for w in range(DMEM // 4):
            f.write(f'{struct.unpack_from("<I", dmem, 4 * w)[0]:08x}\n')


def build():
    fetch_sram_models()
    os.makedirs(BUILD, exist_ok=True)
    srcs = [os.path.join(ROOT, s) for s in FERMATA] + [os.path.join(SIM, 'tb_arch.v')]
    cmd = ['verilator', '--binary', '--timing', '-O2', '-Wno-fatal', '-Wno-lint', '-Wno-style',
           '-DFERMATA_ARCH_MEM', '-DFUNCTIONAL', '--top-module', 'tb_arch', '-Mdir', BUILD, '-o', 'tb_arch',
           '-j', '2'] + srcs
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL)
    return os.path.join(BUILD, 'tb_arch')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('elf_dir', nargs='?',
                    default=os.path.join(ROOT, 'blind', 'arch', 'elfs'))
    ap.add_argument('-k', default='')
    a = ap.parse_args()
    elfs = sorted(e for e in glob.glob(os.path.join(a.elf_dir, '*.elf')) if a.k in os.path.basename(e))
    if not elfs:
        raise SystemExit(f'no ELFs in {a.elf_dir}')
    exe = build()
    os.makedirs(OUT, exist_ok=True)
    tmp = os.path.join(BUILD, 'img')
    os.makedirs(tmp, exist_ok=True)
    rows, npass = [], 0
    for e in elfs:
        name = os.path.basename(e)[:-4]
        hex_images(e, tmp)
        t0 = time.time()
        r = subprocess.run([exe] + [f'+{n}={tmp}/{n}.hex' for n in ('imem_even', 'imem_odd', 'dmem')],
                           capture_output=True, text=True, timeout=1800, cwd=BUILD)
        line = next((x for x in r.stdout.splitlines() if x.startswith('ARCH')), 'ARCH no result')
        # pass: 1 at 0xfff0, and the hart halted on the ELF's own pass ebreak (as on Sail)
        nm = subprocess.run(['llvm-nm', e], capture_output=True, text=True).stdout
        sym = next((int(x.split()[0], 16) for x in nm.splitlines() if x.endswith(' fermata_halt_pass')), None)
        pc = int(line.split('pc=')[1].split()[0], 16) + 0x10000 if 'pc=' in line else None
        ok = 'result=00000001' in line and sym is not None and pc == sym
        npass += ok
        rows.append(f'{"PASS" if ok else "FAIL"} {name:24s} {line[5:]} ({time.time() - t0:.1f} s)')
        print(rows[-1], flush=True)
    rows.append(f'{npass} of {len(elfs)} pass')
    print(rows[-1])
    with open(os.path.join(OUT, 'results.txt'), 'w') as f:
        f.write('\n'.join(rows) + '\n')
    sys.exit(0 if npass == len(elfs) else 1)


if __name__ == '__main__':
    main()
