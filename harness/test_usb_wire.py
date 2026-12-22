"""Known vectors for the USB wire functions (run: .venv/bin/pytest harness)."""
import pytest

import usb_wire as W


def test_crc16_check_value():
    assert W.crc16(b'123456789') == 0xB4C8          # CRC-16/USB check value


def test_crc16_residual():
    # a data packet's payload followed by its CRC leaves the USB residual
    pkt = W.data_packet('DATA0', bytes([0x80, 0x06, 0x00, 0x01, 0x00, 0x00, 0x40, 0x00]))
    crc = 0xFFFF
    for b in pkt[1:]:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    assert crc == 0xB001                              # 0x800D, bit-reversed


def test_setup_token_to_address_0():
    assert W.token('SETUP', 0, 0) == bytes([0x2D, 0x00, 0x10])


def test_pid_bytes():
    assert [W.pid_byte(n) for n in ('OUT', 'IN', 'SETUP', 'DATA0', 'DATA1', 'ACK', 'NAK', 'STALL')] == \
        [0xE1, 0x69, 0x2D, 0xC3, 0x4B, 0xD2, 0x5A, 0x1E]


def test_sync_is_kjkjkjkk():
    states = W.encode(W.handshake('ACK'))
    assert states[:8] == [W.K, W.J, W.K, W.J, W.K, W.J, W.K, W.K]
    assert states[-3:] == [W.SE0, W.SE0, W.J]


def test_stuffing_after_six_ones():
    assert W.stuff([1] * 7) == [1, 1, 1, 1, 1, 1, 0, 1]
    assert W.stuff([1] * 6 + [0]) == [1, 1, 1, 1, 1, 1, 0, 0]


@pytest.mark.parametrize('pkt', [
    W.token('IN', 0x15, 0xE), W.token('SETUP', 1, 0), W.handshake('NAK'),
    W.data_packet('DATA1', b''), W.data_packet('DATA0', bytes(range(8))),
    W.data_packet('DATA1', b'\xff' * 8), W.data_packet('DATA0', b'\x7e\xfc\xff\x3f\x00\x01\xfe\x7f')])
def test_round_trip(pkt):
    assert W.decode(W.encode(pkt)) == pkt
    name, _ = W.parse(pkt)
    assert name in W.PID


def test_parse_rejects_bad_crc():
    pkt = bytearray(W.data_packet('DATA0', b'abc'))
    pkt[1] ^= 1
    with pytest.raises(ValueError):
        W.parse(bytes(pkt))
    tok = bytearray(W.token('OUT', 3, 1))
    tok[2] ^= 0x80
    with pytest.raises(ValueError):
        W.parse(bytes(tok))


def test_decode_rejects_stuffing_violation():
    states = W.nrzi(W.bits_lsb_first(bytes([W.SYNC, 0xFF, 0xFF]))) + [W.SE0, W.SE0, W.J]
    with pytest.raises(ValueError):
        W.decode(states)
