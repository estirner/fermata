"""Low-speed USB on the wire: PIDs, CRC5 and CRC16, packets, bit stuffing, NRZI.

Pure Python, no simulator: the cocotb host model, the USB/IP bridge and the
gate-level replay all build and check packets with these functions.

Line states are (dp, dm) pairs. Low speed idles in J, which is D- high:
J = (0, 1), K = (1, 0), SE0 = (0, 0). NRZI sends a 0 as a change of state and
a 1 as no change; after six 1s in a row the sender stuffs a 0. Bytes go out
least significant bit first, and every packet starts with the SYNC byte 0x80
(seven 0s and a 1) and ends with an EOP: two bit times of SE0, then J.
"""

J, K, SE0 = (0, 1), (1, 0), (0, 0)

PID = {'OUT': 0x1, 'IN': 0x9, 'SETUP': 0xD, 'DATA0': 0x3, 'DATA1': 0xB,
       'ACK': 0x2, 'NAK': 0xA, 'STALL': 0xE}
PID_NAME = {v: k for k, v in PID.items()}
TOKENS = ('OUT', 'IN', 'SETUP')
DATA = ('DATA0', 'DATA1')
HANDSHAKES = ('ACK', 'NAK', 'STALL')
SYNC = 0x80


def pid_byte(name):
    p = PID[name]
    return p | ((~p & 0xF) << 4)


def crc5(value, nbits=11):
    """USB token CRC over the 11 bits address + endpoint (LSB first), sent LSB first."""
    crc = 0x1F
    for i in range(nbits):
        if (crc ^ (value >> i)) & 1:
            crc = (crc >> 1) ^ 0x14
        else:
            crc >>= 1
    return crc ^ 0x1F


def crc16(data):
    """USB data CRC (CRC-16/USB: reflected 0x8005, init and final XOR 0xFFFF)."""
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc ^ 0xFFFF


def token(name, addr, endp):
    v = (addr & 0x7F) | ((endp & 0xF) << 7)
    v |= crc5(v) << 11
    return bytes([pid_byte(name), v & 0xFF, v >> 8])


def data_packet(name, payload=b''):
    c = crc16(payload)
    return bytes([pid_byte(name)]) + bytes(payload) + bytes([c & 0xFF, c >> 8])


def handshake(name):
    return bytes([pid_byte(name)])


def parse(pkt):
    """Check a received packet (without SYNC) and return (pid name, fields) or raise ValueError."""
    if not pkt:
        raise ValueError('empty packet')
    p = pkt[0]
    if (p & 0xF) != (~p >> 4) & 0xF:
        raise ValueError(f'PID check bits wrong: {p:#04x}')
    name = PID_NAME.get(p & 0xF)
    if name is None:
        raise ValueError(f'unknown PID {p:#04x}')
    if name in TOKENS:
        if len(pkt) != 3:
            raise ValueError(f'{name} token of {len(pkt)} bytes')
        v = pkt[1] | (pkt[2] << 8)
        if crc5(v & 0x7FF) != v >> 11:
            raise ValueError(f'{name} token CRC5 wrong')
        return name, {'addr': v & 0x7F, 'endp': (v >> 7) & 0xF}
    if name in DATA:
        if len(pkt) < 3:
            raise ValueError(f'{name} packet of {len(pkt)} bytes')
        payload = bytes(pkt[1:-2])
        if crc16(payload) != pkt[-2] | (pkt[-1] << 8):
            raise ValueError(f'{name} CRC16 wrong')
        return name, {'data': payload}
    if len(pkt) != 1:
        raise ValueError(f'{name} handshake of {len(pkt)} bytes')
    return name, {}


def bits_lsb_first(data):
    return [(b >> i) & 1 for b in data for i in range(8)]


def stuff(bits):
    """Insert a 0 after every run of six 1s."""
    out, ones = [], 0
    for b in bits:
        out.append(b)
        ones = ones + 1 if b else 0
        if ones == 6:
            out.append(0)
            ones = 0
    return out


def nrzi(bits, state=J):
    """Line states for a bit sequence, starting from the given idle state."""
    out = []
    for b in bits:
        if not b:
            state = K if state == J else J
        out.append(state)
    return out


def encode(pkt):
    """Line states of a whole packet: SYNC, the packet bytes, then EOP (SE0, SE0, J)."""
    return nrzi(stuff(bits_lsb_first(bytes([SYNC]) + bytes(pkt)))) + [SE0, SE0, J]


def decode(states):
    """Bytes of a packet from its line states, one per bit, starting at the first K
    and running to the first SE0. Checks SYNC and bit stuffing; returns the bytes
    after SYNC, or raises ValueError."""
    bits, prev, ones = [], J, 0
    for s in states:
        if s == SE0:
            break
        if s not in (J, K):
            raise ValueError(f'invalid line state {s}')
        b = 1 if s == prev else 0
        prev = s
        if ones == 6:
            if b:
                raise ValueError('bit stuffing violation')
            ones = 0
            continue
        ones = ones + 1 if b else 0
        bits.append(b)
    else:
        raise ValueError('no EOP')
    if len(bits) % 8:
        raise ValueError(f'{len(bits)} bits is not whole bytes')
    data = bytes(sum(bits[i + j] << j for j in range(8)) for i in range(0, len(bits), 8))
    if not data or data[0] != SYNC:
        raise ValueError(f'bad SYNC {data[:1].hex()}')
    return data[1:]
