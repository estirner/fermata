"""The demo board's RP2350 as Fermata's JTAG adapter, so the chip loads its
firmware through its debug port with nothing else attached (the chip has no
loader of its own: docs/architecture.md section 3.2).

On the board (Tiny Tapeout's MicroPython SDK), copy this file and run it:
it clocks the chip, releases its reset, and then speaks OpenOCD's
remote_bitbang protocol over USB serial, driving TCK, TMS and TDI on
ui[0], ui[1], ui[2] and reading TDO on uo[7]. On the PC:

    socat TCP-LISTEN:44853,reuseaddr FILE:/dev/ttyACM0,raw,echo=0
    openocd -f sim/openocd-fermata.cfg          # remote_bitbang on localhost:44853
    (gdb) target extended-remote :3333; load fw/act1/fw.elf

The protocol: one ASCII byte per pin change, '0'-'7' set TCK, TMS and TDI
(bits 2, 1, 0); 'R' asks for TDO, answered '0' or '1'; 'Q' quits; 'B', 'b'
(blink) and 'r'-'u' (reset lines) are accepted and ignored. TCK may run at
most at a fifteenth of the chip's clock; bit-banged MicroPython is far below.

`serve` is the protocol alone, so sim/bridge_check.py runs this same code in
CPython against the simulated chip.
"""


def serve(read, write, set_pins, tdo):
    """Bytes from read() (b'' ends) drive set_pins(tck, tms, tdi); 'R' writes tdo()."""
    while True:
        b = read()
        if not b:
            return
        c = b[0]
        if 0x30 <= c <= 0x37:
            v = c - 0x30
            set_pins(v >> 2 & 1, v >> 1 & 1, v & 1)
        elif c == 0x52:                           # 'R'
            write(b'1' if tdo() else b'0')
        elif c == 0x51:                           # 'Q'
            return


def main(clock_hz=60_000_000):                    # on the RP2350
    import sys
    from ttboard.demoboard import DemoBoard
    tt = DemoBoard.get()
    tt.shuttle.tt_um_estirner_fermata.enable()
    tt.clock_project_PWM(clock_hz)
    tt.reset_project(True)
    tt.ui_in.value = 0
    tt.reset_project(False)
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer

    def set_pins(tck, tms, tdi):
        tt.ui_in.value = (tt.ui_in.value & 0xf8) | tdi << 2 | tms << 1 | tck

    serve(lambda: stdin.read(1), lambda s: (stdout.write(s), stdout.flush()), set_pins,
          lambda: tt.uo_out[7])


if __name__ == '__main__':
    main()
