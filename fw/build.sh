#!/bin/sh
# Build one firmware image: fw/build.sh <dir>. Writes <dir>/fw.elf, fw.dis and
# the SRAM images imem_even.hex, imem_odd.hex (16-bit halfwords) and dmem.hex.
set -e
here=$(cd "$(dirname "$0")" && pwd)
d=$(cd "$1" && pwd)
opt=-O2
[ -f "$d/OPT" ] && opt=$(cat "$d/OPT")             # an image may ask for -Os to fit the 4 KB SRAM
clang --target=riscv32 -march=rv32ec -mabi=ilp32e $opt -g -ffreestanding -nostdlib -fno-pic \
    -mno-relax -fuse-ld=lld -I"$here/common" -T"$here/common/link.ld" -Wl,--no-relax \
    "$here/common/crt0.S" "$d"/*.c -o "$d/fw.elf"
llvm-objdump -d --no-show-raw-insn "$d/fw.elf" > "$d/fw.dis"
python3 -I "$here/mkhex.py" "$d/fw.elf" "$d"
