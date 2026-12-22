"""ELF loadable segments to $readmemh images for the Fermata SRAMs."""
import struct
import sys

elf, out = sys.argv[1], sys.argv[2]
data = open(elf, 'rb').read()
assert data[:4] == b'\x7fELF' and data[4] == 1, 'need a 32-bit ELF'
phoff, = struct.unpack_from('<I', data, 28)
phentsize, phnum = struct.unpack_from('<HH', data, 42)
imem, dmem = bytearray(4096), bytearray(2048)
for i in range(phnum):
    p_type, p_offset, _, p_paddr, p_filesz, _, _, _ = struct.unpack_from('<8I', data, phoff + i * phentsize)
    if p_type != 1 or p_filesz == 0:
        continue
    seg = data[p_offset:p_offset + p_filesz]
    if 0x10000 <= p_paddr < 0x11000:
        imem[p_paddr - 0x10000:p_paddr - 0x10000 + len(seg)] = seg
    elif p_paddr < 0x800:
        dmem[p_paddr:p_paddr + len(seg)] = seg
    else:
        raise SystemExit(f'segment at {p_paddr:#x} is outside both SRAMs')
with open(f'{out}/imem_even.hex', 'w') as e, open(f'{out}/imem_odd.hex', 'w') as o:
    for w in range(1024):
        e.write(f'{imem[4 * w] | imem[4 * w + 1] << 8:04x}\n')
        o.write(f'{imem[4 * w + 2] | imem[4 * w + 3] << 8:04x}\n')
with open(f'{out}/dmem.hex', 'w') as f:
    for w in range(512):
        f.write(f'{struct.unpack_from("<I", dmem, 4 * w)[0]:08x}\n')
