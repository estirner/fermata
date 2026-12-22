"""An ELF's loadable words as text, "address value" in hex, one a line:
usage: python3 fw/elf2words.py fw/hello/fw.elf > test/program.txt"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'harness'))
from elf import elf_segments  # noqa: E402

for addr, seg in elf_segments(sys.argv[1]):
    for i, v in enumerate(struct.unpack(f'<{len(seg) // 4}I', seg)):
        print(f'{addr + 4 * i:08x} {v:08x}')
