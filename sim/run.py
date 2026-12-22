"""Build and run the harness simulations with cocotb's Python runner.

usage: .venv/bin/python sim/run.py [usb|usbip|eth|lane|spike|spike_gl] [--sim verilator|icarus] [--clk 60e6] [--dump]

`spike` builds Fermata (src/) with the IHP SRAM macro models, fetched once
from IHP-Open-PDK into sim/.cache/sram, and the firmware in fw/spike.
`spike_gl` runs the same tests on the hardened netlist (Icarus only).
"""
import argparse
import os
import subprocess
import sys
import urllib.request

from cocotb_tools.runner import Verilator, VerilatorControlFile, get_results, get_runner

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIM = os.path.join(ROOT, 'sim')
RTL = os.path.join(ROOT, 'rtl')
HARNESS = os.path.join(ROOT, 'harness')
SRAM = os.path.join(SIM, '.cache', 'sram')
PDK_SRAM = ('https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/2bbec755/'
            'ihp-sg13g2/libs.ref/sg13g2_sram/verilog/')       # sg13cmos5l_sram links here; Apache-2.0
SRAM_MODELS = ['RM_IHPSG13_1P_1024x16_c2_bm_bist.v', 'RM_IHPSG13_1P_512x32_c2_bm_bist.v',
               'RM_IHPSG13_2P_64x32_c2.v', 'RM_IHPSG13_1P_core_behavioral_bm_bist.v',
               'RM_IHPSG13_2P_core_behavioral_ideal.v']
FERMATA = ['src/project.v', 'src/fermata_soc.v', 'src/fermata_core.v', 'src/fermata_rvc.v', 'src/fermata_crc.v',
           'src/fermata_io.v', 'src/fermata_pins.v', 'src/fermata_lane.v',
           'src/hazard3/hazard3_dm.v', 'src/hazard3/hazard3_jtag_dtm.v', 'src/hazard3/hazard3_jtag_dtm_core.v',
           'src/hazard3/hazard3_apb_async_bridge.v', 'src/hazard3/hazard3_reset_sync.v',
           'src/hazard3/hazard3_sync_1bit.v'] + [os.path.join(SRAM, m) for m in SRAM_MODELS]

TESTS = {
    'usb': dict(top='tb_usb', sources=['rtl/usb_ls_hid.v', 'sim/tb_usb.v'], module='test_usb_dut'),
    'usbip': dict(top='tb_usb', sources=['rtl/usb_ls_hid.v', 'sim/tb_usb.v'], module='test_usbip_live'),
    'eth': dict(top='tb_eth', sources=['rtl/eth10_tx_ping.v', 'sim/tb_eth.v'], module='test_eth_tap'),
    'lane': dict(top='tb_lane', sources=['src/fermata_lane.v', 'sim/tb_lane.v'], module='test_lane', timing=True),
    'phy': dict(top='tb_lane', sources=['src/fermata_lane.v', 'sim/tb_lane.v'], module='test_phy', timing=True),
    'sync': dict(top='tb_lane', sources=['src/fermata_lane.v', 'sim/tb_lane.v'], module='test_sync', timing=True),
    'spike': dict(top='tb_spike', sources=['rtl/usb_ls_hid.v', 'rtl/eth10_tx_ping.v', 'sim/jtag_player.v', 'sim/tb_spike.v'] + FERMATA, module='test_spike',
                  fw='fw/spike'),
    'hid': dict(top='tb_chip', sources=['sim/jtag_player.v', 'sim/spi_player.v', 'sim/tb_chip.v'] + FERMATA, module='test_hid',
                fw='fw/hid'),
    'act1': dict(top='tb_chip', sources=['sim/jtag_player.v', 'sim/spi_player.v', 'sim/tb_chip.v'] + FERMATA, module='test_act1',
                 fw='fw/act1'),
    'act2': dict(top='tb_chip', sources=['sim/jtag_player.v', 'sim/spi_player.v', 'sim/tb_chip.v'] + FERMATA, module='test_act2',
                 fw='fw/act2'),
    'gallery': dict(top='tb_chip', sources=['sim/jtag_player.v', 'sim/spi_player.v', 'sim/tb_chip.v'] + FERMATA, module='test_gallery',
                    fw='fw/gallery'),
    'gallery2': dict(top='tb_chip', sources=['sim/jtag_player.v', 'sim/spi_player.v', 'sim/tb_chip.v'] + FERMATA, module='test_gallery2',
                     fw='fw/gallery2'),
    'gallery3': dict(top='tb_chip', sources=['sim/jtag_player.v', 'sim/spi_player.v', 'sim/tb_chip.v'] + FERMATA,
                     module='test_gallery3', fw='fw/gallery3'),
    'figure': dict(top='tb_chip', sources=['sim/jtag_player.v', 'sim/spi_player.v', 'sim/tb_chip.v'] + FERMATA, module='test_figure',
                   fw='fw/act1'),
    'haltmap': dict(top='tb_chip', sources=['sim/jtag_player.v', 'sim/spi_player.v', 'sim/tb_chip.v'] + FERMATA, module='test_haltmap',
                    fw='fw/hid'),
    'safept': dict(top='tb_spike', sources=['rtl/usb_ls_hid.v', 'rtl/eth10_tx_ping.v', 'sim/jtag_player.v',
                                            'sim/tb_spike.v'] + FERMATA, module='test_safept', fw='fw/safept'),
}

# The hardened netlist in place of src/: the IHP cell models and the same SRAM
# models, in Icarus with zero delays (GL_TEST, as Tiny Tapeout's gate-level
# tests). FERMATA_NETLIST picks the netlist; the default is the submitted one.
STDCELL = os.path.expanduser('~/.local/share/fermata/pdk-e73adb4/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/verilog')
NETLIST = os.environ.get('FERMATA_NETLIST', os.path.join(ROOT, 'gds/tt_um_estirner_fermata.v'))
GL_SOURCES = [NETLIST, os.path.join(STDCELL, 'sg13cmos5l_stdcell.v'), os.path.join(STDCELL, 'sg13cmos5l_udp.v')] + \
    [os.path.join(SRAM, m) for m in SRAM_MODELS]
TESTS['spike_gl'] = dict(TESTS['spike'], gl=True,
                         sources=['rtl/usb_ls_hid.v', 'rtl/eth10_tx_ping.v', 'sim/jtag_player.v', 'sim/tb_spike.v'] + GL_SOURCES)


class FastVerilator(Verilator):
    """cocotb's Verilator runner without --public-flat-rw, which keeps Verilator
    from optimising anything; a control file names the signals tests read."""

    def _build_command(self):
        cmds = super()._build_command()
        cmds[0] = [c for c in cmds[0] if c != '--public-flat-rw']
        cmds[1] = cmds[1] + ['OPT_FAST=-O2']
        return cmds


def fetch_sram_models():
    os.makedirs(SRAM, exist_ok=True)
    for m in SRAM_MODELS:
        path = os.path.join(SRAM, m)
        if not os.path.exists(path):
            urllib.request.urlretrieve(PDK_SRAM + m, path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('which', nargs='?', default='usb', choices=sorted(TESTS))
    ap.add_argument('--sim', default='verilator', choices=['verilator', 'icarus'])
    ap.add_argument('--clk', type=float, default=60e6)
    ap.add_argument('--dump', action='store_true')
    ap.add_argument('--testcase', default=None)
    ap.add_argument('--visible', action='store_true', help='every signal visible to tests (slower)')
    ap.add_argument('--gl', action='store_true', help='the hardened netlist in place of src/ (FERMATA_NETLIST)')
    a = ap.parse_args()
    t = TESTS[a.which]
    if a.gl and not t.get('gl'):
        if not set(FERMATA) <= set(t['sources']):
            raise SystemExit(f'{a.which} does not build the chip')
        t = dict(t, gl=True, sources=[x for x in t['sources'] if x not in FERMATA] + GL_SOURCES)
    if t.get('gl'):
        a.sim = 'icarus'
    cpb = round(a.clk / 1.5e6)
    params = {'CPB': cpb} if t['top'] in ('tb_usb', 'tb_spike') else {'HB': round(a.clk * 50e-9), 'CLK_HZ': int(a.clk)}
    if t['top'] == 'tb_lane':
        params = {'CLK_HALF_NS': round(0.5e9 / a.clk, 3)}
    if t['top'] == 'tb_chip':
        params = {'CLK_HALF_NS': round(0.5e9 / a.clk, 3), 'JP_N': int(os.environ.get('JP_N', 2048))}
    if t['top'] == 'tb_spike':
        params['CLK_HALF_NS'] = round(0.5e9 / a.clk, 3)
        params['JP_N'] = int(os.environ.get('JP_N', 2048))
        params['HB'] = round(a.clk * 50e-9)
        params['CLK_HZ'] = int(a.clk)
    if 'JTAG_HALF' in os.environ and t['top'] in ('tb_chip', 'tb_spike'):
        params['JTAG_HALF'] = int(os.environ['JTAG_HALF'])      # core clocks per half TCK: 8 (3.75 MHz) unless set, 3 is 10 MHz
    plusargs = []
    if 'fw' in t:
        fetch_sram_models()
        fw = os.path.join(ROOT, os.environ.get('FW_IMAGE', t['fw']))     # FW_IMAGE serves another image
        subprocess.run([os.path.join(ROOT, 'fw', 'build.sh'), fw], check=True)
        os.environ['FW_DIR'] = fw
        if os.environ.get('SPIKE_LOAD') == '1':         # harts boot halted, SRAMs empty: the debugger loads
            params['BOOT_HALTED'] = 15
        else:
            if t.get('gl') or os.environ.get('SPIKE_HALTED') == '1':
                params['BOOT_HALTED'] = 15              # as the chip is built; the netlist has no parameter
            plusargs = [f'+{n}={os.path.join(fw, n)}.hex' for n in ('imem_even', 'imem_odd', 'dmem')]
    if a.which in ('gallery', 'gallery2', 'gallery3') and not os.environ.get('WIRELOG'):
        # the netlist's outputs apart: sim/gallery*/ holds the RTL's, committed
        os.environ['WIRELOG'] = os.path.join(SIM, *(['logs', 'gl'] if a.gl else []), a.which, 'wire.log')
        os.makedirs(os.path.dirname(os.environ['WIRELOG']), exist_ok=True)
    if os.environ.get('WIRELOG'):                       # tb_chip's pad log, for sim/wirelog.py and sigrok
        os.environ['WIRELOG'] = os.path.abspath(os.environ['WIRELOG'])
        plusargs.append('+WIRELOG=' + os.environ['WIRELOG'])
    fast = 'fw' in t and a.sim == 'verilator' and not a.visible
    runner = FastVerilator() if fast else get_runner(a.sim)
    sources = [os.path.join(ROOT, s) for s in t['sources']]
    if fast:
        vlt = 'chip.vlt' if t['top'] == 'tb_chip' else 'spike.vlt'
        sources.insert(1, VerilatorControlFile(os.path.join(SIM, vlt)))
    build_args = ['-Wno-fatal', '-Wno-DECLFILENAME', '-Wno-UNUSEDPARAM', '-Wno-UNUSEDSIGNAL'] \
        if a.sim == 'verilator' else []
    defines = {'DUMP': 1} if a.dump else {}
    if 'fw' in t:
        defines['FUNCTIONAL'] = 1
    if t.get('gl'):
        defines['GL_TEST'] = 1
        os.environ['GL_TEST'] = '1'                 # the tests read it
    if ('fw' in t or t.get('timing')) and a.sim == 'verilator':
        build_args += ['--timing']              # the testbench clock and the SRAM models' #0 checks
    if a.dump and a.sim == 'verilator':
        build_args += ['--trace-fst', '--trace-structs']
    build_dir = os.path.join(SIM, 'sim_build', f'{a.which}_{a.sim}' + ('_visible' if a.visible else '') +
                             ('_gl' if a.gl else '') + (f'_{a.testcase}' if a.testcase and not a.gl else ''))
    runner.build(sources=sources, hdl_toplevel=t['top'],
                 includes=[RTL], parameters=params, defines=defines, build_args=build_args,
                 build_dir=build_dir, timescale=('1ns', '1ps'), always=True, waves=a.dump)
    sys.path[:0] = [HARNESS, SIM]
    os.environ['PYTHONPATH'] = os.pathsep.join([HARNESS, SIM, os.environ.get('PYTHONPATH', '')])
    os.environ['CLK_HZ'] = str(a.clk)
    results = runner.test(hdl_toplevel=t['top'], test_module=t['module'], test_dir=SIM, build_dir=build_dir,
                          testcase=a.testcase, waves=a.dump, plusargs=plusargs)
    tests, failed = get_results(results)        # the runner itself returns normally when a test fails
    if failed or not tests:
        raise SystemExit(f'{a.which}: {failed} of {tests} tests failed')


if __name__ == '__main__':
    main()
