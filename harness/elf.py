"""A 32-bit ELF's loadable segments, for the loaders."""
import struct


def elf_segments(path):
    """The ELF's loadable segments as (address, bytes), padded to whole words."""
    data = open(path, 'rb').read()
    assert data[:4] == b'\x7fELF' and data[4] == 1, 'need a 32-bit ELF'
    phoff, = struct.unpack_from('<I', data, 28)
    phentsize, phnum = struct.unpack_from('<HH', data, 42)
    segs = []
    for i in range(phnum):
        p_type, p_offset, _, p_paddr, p_filesz, _, _, _ = struct.unpack_from('<8I', data, phoff + i * phentsize)
        if p_type == 1 and p_filesz:
            seg = data[p_offset:p_offset + p_filesz]
            segs.append((p_paddr, seg + bytes(-len(seg) % 4)))
    return segs
