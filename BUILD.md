# Building and running Fermata

Fermata is a RISC-V protocol chip for Tiny Tapeout's TTIHP27a shuttle (TT, a
service that places small designs on a shared chip; the process is IHP's
sg13cmos5l CMOS). This file lists the tools, then how to build the firmware,
run the simulations and harden the design, and last the traps that have cost
time already.

## Tools

| Tool | Version | Where |
|---|---|---|
| Verilator | 5.052 | `/usr/bin/verilator`, the default simulator |
| Icarus Verilog | 13.0 | `/usr/bin/iverilog`, `--sim icarus` |
| cocotb | 2.0.1 (Python 3.12) | `protocol-emulator/.venv`; run simulations with `.venv/bin/python` |
| LibreLane | 3.1.0rc1 | `protocol-emulator/.venv-tt31`; a hardening flow (OpenLane 2's successor) |
| IHP-Open-PDK (process design kit, PDK) | commit e73adb4 | `~/.local/share/fermata/pdk-e73adb4/ihp-sg13cmos5l` |
| tt-support-tools | branch `main` | `protocol-emulator/tt`, a symlink to `~/.local/share/fermata/tt-support-tools-main` |
| OSS CAD Suite (Yosys, ABC, SymbiYosys) | 2026-10-26 | `~/.local/share/fermata/oss-cad-suite` |
| flashrom | 1.8.0 | `~/.local/share/fermata/flashrom/root/usr/bin/flashrom` (`FERMATA_FLASHROM`) |
| clang, llvm-objdump, llvm-nm | 23.1.3 | `/usr/bin`; clang targets `riscv32` |
| OpenOCD | 0.12.0-01004-g9ea7f3d64 (2026-08-27 snapshot) | `/usr/bin/openocd` |
| gdb | 18.1, architecture `riscv:rv32` | `/usr/bin/gdb` |
| usbip-utils | 2.0 | `/usr/bin/usbip` |
| sigrok-cli | 0.7.2 | `/usr/bin/sigrok-cli`, an independent USB decoder for waveforms |
| Docker | any recent | LibreLane runs in `ghcr.io/librelane/librelane:3.1.0rc1` |
| systemd | 262 | user units; long hardening runs live there |

The hardening versions are those of `tt-gds-action@ttihp27a`, the workflow
that checks a submission. Hardening runs inside the Docker image; its PDK is
the host's, mounted at the same path. Docker cannot use the NTFS data disk.
Tiny Tapeout's precheck needs Nix, which is not installed here:
`harden/precheck.sh GDS LEF [NETLIST]` runs it in a container that has Nix
(`harden/precheck/Dockerfile`).

## Firmware

`fw/build.sh <dir>` builds one image: clang, `--target=riscv32 -march=rv32ec
-mabi=ilp32e`, lld, no libc. It writes `<dir>/fw.elf`, `<dir>/fw.dis` and the
SRAM images `imem_even.hex`, `imem_odd.hex` (16-bit halfwords) and `dmem.hex`.
`fw/common/` holds `crt0.S`, the linker script `link.ld` and `fermata.h`
(`pe.wait`, `pe.crc`, `pe.safe`). `fw/hello` is the smallest useful image;
`fw/elf2words.py` turns an ELF into the word list that `test/` loads.

`sim/run.py spike` runs `fw/build.sh` itself, so a simulation always sees the
current firmware; run `fw/build.sh fw/spike` by hand only to read `fw.dis`.

## Simulations

`sim/all.sh [suite ...]` builds the firmware and runs every RTL suite, `JOBS`
at a time (default 4), in about two and a half minutes. One suite:
`sim/run.py TARGET [--sim verilator|icarus] [--clk 60e6] [--dump] [--testcase
NAME] [--visible] [--gl]`. Run it with `.venv/bin/python`; the default clock
is 60 MHz (the chip's design clock) and `--dump` writes FST waveform files.
The short test that Tiny Tapeout's workflow runs is `test/` (`test/README.md`).

| Target | What it runs |
|---|---|
| `usb` | the reference low-speed HID (human interface device) device and the kernel-free host model; enumerates, checks descriptors, polls the interrupt endpoint |
| `usbip` | the same device served over USB/IP (USB over IP) on 127.0.0.1:3240 for the real kernel: `sudo -n usbip attach -r 127.0.0.1 -b 1-1`; writes `sim/usbip_session.json` (URBs and bus packets) for gate-level replay; ends on detach or after `LIVE_IDLE_S` (default 900 s) |
| `eth` | the reference 10BASE-T transmitter; `TAP=tap0` writes each frame into the TAP device (a virtual Ethernet interface) and waits for the kernel's echo reply |
| `spike` | Fermata, its debug port and both reference devices; testcases include `core_runs` (counters on all four harts) and `live` (OpenOCD on both sides); `SPIKE_HALTED=1` boots every hart halted, as the chip is built, and runs `debug_resume` instead of `core_runs`; `SPIKE_LOAD=1` also leaves the SRAMs empty and runs `debug_load` (the firmware through the debug port, `harness/dm_driver.py`) |
| `lane` | both lanes on their own (`sim/tb_lane.v`): lane 0 as a USB device against the harness's host model, lane 1 as 10BASE-T, and a CAN-like setting; `docs/blocks/lane.md` |
| `phy` | the lanes on real lines (`sim/test_phy.py`): USB crossovers, jitter, clock offset and end-of-packet widths at the standard's limits, 10BASE-T jitter; `PHY_N` scales it |
| `sync` | the lanes' clocked modes: SPI target in all four modes, full and half duplex, parked replies; SPI master |
| `safept` | the whole chip with `fw/safept`: halts that wait for a lane's gap, a forced halt, firmware mode, a safe step, both trigger types |
| `hid` | the whole chip as the USB device (`sim/tb_chip.v`, `fw/hid`): the reference enumeration; `HID_LIVE=1 --testcase chip_live` serves it over USB/IP and OpenOCD (any image with `FW_IMAGE=fw/...`) |
| `act1` | `fw/act1`: USB HID on hart 0, ARP and ping on hart 1, isolation in both directions; `ETH_LIVE=1 --testcase eth_live` bridges a TAP device |
| `act2` | `fw/act2`: i2c-tiny-usb on hart 0, the I2C master on hart 1, an LM75 on hart 2; a breakpoint stretches SCL |
| `gallery2` | `fw/gallery2`: DALI, DMX512, IR NEC, 1-Wire (a device model in `tb_chip.v`), judged as `gallery` |
| `gallery3` | `fw/gallery3`: the chip as a SPI flash under the real `flashrom` (`harness/serprog_server.py`, `sim/spi_player.v`), with a halt on the erase command; a 15 MHz SPI master and I2S on lane 1 |
| `gallery` | `fw/gallery`: UART, SPI, CAN 2.0A and WS2812, one per hart; the wire log (`sim/gallery/wire.log`, tb_chip's `+WIRELOG`) goes to sigrok's decoders (`sim/gallery_judge.py`, which reruns on a saved log); a polite and a forced halt mid-CAN-frame, a polite halt mid-SPI-transaction |
| `haltmap` | act 3: one interrupt IN with the halt request at each bit offset (`HALTMAP_RUNS`, 181 for the published map; `HALTMAP_STEP`); writes `sim/haltmap.json` |
| `figure` | records the session drawn in `docs/pause.svg`: USB polls and pings through a halt in the middle of a packet; `docs/figures.py` draws it |
| `spike_gl` | the same tests on the hardened netlist (`FERMATA_NETLIST`, default `gds/tt_um_estirner_fermata.v`) in Icarus with IHP's cell models and zero delays; harts boot halted, so it runs `debug_resume` (JTAG resumes all four, halts hart 2 alone, reads its `sp` and `a0`) and `dmi_transport`, about a minute; `SPIKE_LOAD=1` runs `debug_load` instead. `debug_resume` writes `sim/debug_snapshot_{gl,rtl}.json`; the two files must be equal |

The `spike` target fetches the IHP SRAM models once into `sim/.cache/sram`.
Verilator builds without cocotb's `--public-flat-rw` (which blocks
optimisation); `sim/spike.vlt` names the few signals the tests read, and
`--visible` exposes all of them. Build directories are
`sim/sim_build/<target>_<sim>[_visible]`.

Live sessions, each unattended, logs in `sim/live/`:

- `sim/live_chip.py [--trigger]`: the chip's USB device in Linux inside a
  virtme-ng VM (as root; `sim/vm_hid.sh` reads hidraw), with OpenOCD halting
  hart 0 or setting a wire breakpoint; `--host` attaches to this machine's
  kernel instead (needs the root setup below).
- `sh sim/live_eth.sh [count]`: tap0 in an unprivileged user and network
  namespace, the chip's Ethernet bridged to it, and `ping 10.77.0.2`; no root.
- `sim/live_act2.py`: act 2 with the VM's mainline i2c-tiny-usb and lm75
  drivers (`sim/vm_i2c.sh`) and an OpenOCD breakpoint on the sensor.
- `sim/bridge_check.py`: the demo board's JTAG bridge (`fw/host/jtag_bridge.py`)
  in front of the simulated chip; OpenOCD loads firmware through it.

The live simulations get one whole core (`CPUQuota=100%`): they are single
threaded, and a debugger's commands must fit inside the drivers' wall-clock
limits.

Hardening probes: `harden/variant.py` writes floorplan variants,
`harden/probe.sh NAME CONFIG [LAST [FIRST INPUT]]` runs LibreLane from the saved
synthesis (or any later state) as a systemd unit, and `harden/probe_report.py`
prints a probe's global-routing overflow and the guide boxes inside macros.
`harden/paths.sh STEP_DIR [COUNT [CORNER [max|min]]]` lists the worst setup or
hold paths of any step's database.
Gate level: `sim/run.py <target> --gl` uses `FERMATA_NETLIST` (default
`gds/tt_um_estirner_fermata.v`); Icarus is slow (act 2 takes 80 to 110 minutes).
Proofs (OSS CAD Suite, found on the `PATH` or in `~/.local/share/fermata`).
The first seven also run on GitHub (`.github/workflows/formal.yaml`):

| Script | What it proves | Time |
|---|---|---|
| `formal/gate/run.sh [RUN_DIR [NETLIST]]` | the netlist in `gds/`, or a run's, is the RTL; then four netlists with a wrong gate are refused. Needs the cells' Liberty file (`PDK_ROOT`, or `LIBERTY` with its path) | 1 min |
| `formal/iso/run.sh` | no hart disturbs another; then six broken designs are refused | 30 s |
| `formal/halt/run.sh` | a halt takes effect within its bound | 1 min |
| `formal/lane/run.sh` | a parked lane sends only prepared replies | 20 s |
| `formal/lane15/run.sh` | lane 1.5 at its defaults is the old lane | 20 s |
| `formal/addr/run.sh` | the jump-range check | 10 s |
| `formal/sp/run.sh` | safepoints change nothing unused | 10 min |
| `formal/xw/run.sh`, `formal/iow/run.sh` | the earlier pipeline steps change nothing (`formal/ref` holds the versions they compare) | 30 min each |

`formal/cap.sh` keeps each job to one CPU core where systemd allows it.
`sim/mutants.py` plants twelve bugs in the lane; each must fail its test.

Root setup, once per boot (the user runs it; only for `--host` and the
spike's own live session):

```sh
sudo modprobe vhci-hcd
sudo ip tuntap add dev tap0 mode tap user "$USER"
ip link set tap0 address 02:00:00:00:00:fe
ip addr add 10.77.0.1/24 dev tap0
ip link set tap0 up
ip neigh replace 10.77.0.2 lladdr 02:00:00:00:00:01 dev tap0
```

A sudoers file can let your user run without a password exactly
`usbip attach -r 127.0.0.1 -b 1-1`, `usbip detach -p *` and `modprobe
vhci-hcd`.

`sim/live_spike.py [--no-usb] [--load]` runs the whole live session unattended:
it starts `sim/run.py spike --testcase live`, waits for `READY:`, attaches the
USB device, starts OpenOCD on `sim/openocd-fermata.cfg` (remote_bitbang into
the simulated JTAG pins, the chip's debug port; gdb on 3333-3336, Tcl on 6666),
halts and resumes hart 0 while the others run, checks that hart 0's counter
stands still, and tears everything down. `--no-usb` skips the attach, `--load`
boots every hart halted with empty SRAMs and loads `fw/spike/fw.elf` through
the debug port. Logs go to `sim/live/sim.log` and `sim/live/openocd.log`.

## The flexibility trial

`flex/build.sh` compiles the chip's RTL into a small Verilator library (about
15 s), and `python3 flex/run.py [name ...] [--jobs N] [--keep]` builds each
protocol's firmware, runs it three times and judges it with sigrok-cli; it needs
nothing from `.venv`. All 85 take about four minutes with 12 jobs. `--keep`
leaves waveforms and the decoders' text in `flex/build/`; `flex/report.py`
writes `flex/RESULTS.md`. `flex/README.md` has the rules, `docs/isa.md` section
9 how to add a protocol.

## An FPGA board

`fpga/build.sh [45|85]` makes a bitstream for the ECPIX-5; `fpga/test.sh` runs the
short test through the board's top and on the chip's netlist; `fpga/README.md`.

## Hardening

One run is `harden/harden.sh [TAG]`, in this order: `tt_tool.py
--create-user-config --pdk ihp-sg13cmos5l` (merges `src/user_config.json` into
`src/config_merged.json`), `rm -rf runs/TAG`, LibreLane in Docker on
`src/config_merged.json` (directory `runs/TAG`, default `wokwi`, `--manual-pdk`),
then, for `wokwi`, `tt_tool.py --print-stats`. The run uses `$PDK_ROOT` (default
`~/.local/share/fermata/pdk-e73adb4`) and `.venv-tt31/bin` on `PATH`. It takes
about an hour and a quarter on two cores.

Start it as a systemd user service, never from a shell you may close:

```sh
harden/harden-service.sh [TAG]           # FERMATA_CPUS (default 2)
harden/harden-service.sh --dry-run       # print the systemd-run command only
```

| Action | Command |
|---|---|
| Follow | `tail -f runs/harden.log`; `systemctl --user status fermata-harden` |
| Stop | `systemctl --user stop fermata-harden`; then stop LibreLane's container by ID from `docker ps --filter ancestor=ghcr.io/librelane/librelane:3.1.0rc1` (never another container) |
| Summarise | `python3 harden/summary.py runs/TAG` |
| Tiny Tapeout's checks | `harden/precheck.sh GDS LEF [NETLIST]` |

`harden-service.sh` refuses while the unit is active, keeps the old log as
`runs/harden-<UTC timestamp>.log`, and passes `FERMATA_CPUS` to
`harden/docker-capped`, which adds `--cpus=N` to every `docker run`. The
service ends with the line `exit <status>` in `runs/harden.log`; with
`--collect` the unit disappears afterwards.

`harden/summary.py RUN_DIR` prints the last step, whether the flow finished
(`RUN_DIR/final/` exists), failed (the log's `exit` line is non-zero, with the
error lines) or is still running; the detailed-routing pass table; the latest
routing DRC report (types, layers, the fullest 50 um bins and what they
overlap); and, when reached, the KLayout DRC (design rule check) count, LVS (layout
versus schematic), the latest static timing analysis (STA) step's slacks per
corner, utilisation and the power grid's connectivity errors. `--drt-log FILE`
reads the pass table from a saved routing log instead (for example
`runs/drt-2026-10-25.log`). The script is read-only.

Inputs: `src/config.json` is the base LibreLane configuration (macro
placements, `PDN_CFG`, the `Fermata.SramStripes` substitution, thread count,
`DRT_SAVE_DRC_REPORT_ITERS`); `src/user_config.json` holds the TT fields
(design name, source files, die area, DEF template, layers);
`src/pdn_cfg.tcl` and `harden/fermata_pdn.py` draw the power grid and the SRAM
stripes; `harden/stubs/` holds the macros' blackbox netlists for Yosys;
`librelane_plugin_fermata.py` registers `Fermata.SramStripes` and
`Fermata.IRDropReport` (the power check, `harden/irdrop.tcl`) and repairs the
LVS JSON escape bug. The run writes one directory per step under
`runs/TAG/<NN>-<step>/`, plus `flow.log`, `error.log`, `warning.log` and
`final/` at the end.

## Traps

1. **Reset must start high and fall.** `sim/test_usb_dut.py:start()` drives
   `rst_n` to 1, then 0 for 1 us, then 1. Flops clocked by an idle TCK see no
   clock during reset, and Verilator produces no negedge for a signal that
   never started at 1.
2. **Waits use `Timer`, not `ClockCycles`.** `ClockCycles` resumes Python at
   every clock edge, so a 1 ms wait at 60 MHz wakes the test 60,000 times; the
   live loops (`sim/test_spike.py`) use `Timer(5, unit='us')`. The clock
   itself runs in the testbench (`sim/tb_spike.v`), because a cocotb `Clock`
   costs a round trip per edge.
3. **Never rebuild a build directory a live simulation is using.**
   `sim/run.py` passes a fixed `build_dir` and `always=True`, so any second
   `sim/run.py spike` rewrites `sim/sim_build/spike_verilator` under a running
   `sim/live_spike.py`; the live session dies. Use another target or wait.
4. **`tt_tool.py --harden` needs a git remote.** It records the run's commit,
   and fails in a directory that is not the root of a repository, so
   `harden/harden.sh` calls LibreLane directly. `yowasp-yosys` lives in
   `.venv-tt31/bin`, which `harden.sh` puts on `PATH`.
5. **A hardening run dies with the shell that started it.** The 2026-10-25
   run stopped at routing pass 63 of 64. Always start it with
   `harden/harden-service.sh`.
6. **PSM-0069 ("Check connectivity failed") from GeneratePDN is expected.**
   The stock power grid step checks connectivity before `Fermata.SramStripes`
   adds the SRAM stripes; `ERROR_ON_PDN_VIOLATIONS` is 0, so the flow
   continues. The two lines stay in `runs/TAG/error.log`. The check after
   routing (`Fermata.IRDropReport`) must pass: there the SRAMs' supply gaps are
   opened first (`harden/sram_gaps.py`), and any PSM-0069 is a real fault.
7. **The i7 reaches 100 C; keep the CPU capped.** `harden/docker-capped` limits
   the container to `FERMATA_CPUS` (default 2) and `OPENROAD_THREADS` is 2 in
   `src/config.json`. Run other CPU-heavy jobs under
   `systemd-run --user --scope -p CPUQuota=50% -q`; check `sensors` during long
   jobs.
8. **`harden.sh TAG` deletes `runs/TAG`.** A new run destroys the previous run's
   step directories; `harden-service.sh` keeps `runs/harden.log` as the
   evidence for the run it replaces, and `summary.py` can still read a saved
   routing log with `--drt-log`.
9. **`runs/TAG/error.log` is not a verdict.** LibreLane's ERROR-level logger
   records the expected PSM-0069 there while the flow continues. The verdict is
   `RUN_DIR/final/` plus the `exit` line in `runs/harden.log`.
10. **Magic DRC is off and illegal overlaps are allowed.** `RUN_MAGIC_DRC` is
    0 and `ERROR_ON_ILLEGAL_OVERLAPS` is 0 because Magic reads the SRAM LEF
    abstract, whose Metal4 obstruction has a bar the GDS has no metal for;
    KLayout DRC and LVS are the sign-off.
11. **USB needs the kernel prepared.** `vhci_hcd` after every boot, tap0 for
    Ethernet, and `/dev/hidrawN` is root-only. The device is 1209:0001; it must
    never be a keyboard or mouse, because USB/IP attaches to the real desktop.
12. **usbcore's control timeout is 5 s.** A control transfer takes 30-120 ms of
    wall time in Verilator, well inside it; at gate level it is not, so the
    netlist is checked by replaying `sim/usbip_session.json`.
13. **JTAG runs in the TCK domain, and OpenOCD 0.12.0 here is a snapshot.**
    `src/fermata_soc.v` gives the chip `hazard3_jtag_dtm`, whose TAP is clocked
    by TCK itself; `hazard3_apb_async_bridge` crosses into the core clock, so a
    DMI access needs 5 Run-Test/Idle cycles (the DTM's `DTMCS_IDLE_HINT` says
    4; OpenOCD adapts). The installed OpenOCD logs cause 7 as unknown and still
    lists x16-x31 for RV32E targets; gdb 18.1 accepts the 16-register target.
    TCK has its own clock in `src/fermata.sdc` (10 MHz): without one LibreLane
    neither balances its tree nor checks its timing.
14. **Stopping the service does not stop LibreLane's container.**
    `systemctl --user stop fermata-harden` kills the shell and its `docker run`
    client, and the daemon keeps the container running. Find it with `docker ps
    --filter ancestor=ghcr.io/librelane/librelane:3.1.0rc1` and stop that ID
    only; never touch another container.
15. **The SRAM LEFs come through a symlink.**
    `~/.local/share/fermata/pdk-e73adb4/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram` points
    to `../../ihp-sg13g2/libs.ref/sg13g2_sram`; macro sizes and pin shapes are
    read there. The first `spike` run needs the network once for
    `sim/.cache/sram`.
16. **LibreLane's wire estimate is optimistic, and one of its fixes is half
    applied.** Every repair before routing estimates wires from the tech LEF's
    layer values (0.093 fF/um on Metal2-4); OpenRCX finds 1.8 times that
    capacitance, so repair after global routing once saw +0.24 ns where
    sign-off found -2.55 ns. `LAYERS_RC` in `src/config.json` raises it, but
    the estimate before global routing averages the layers that
    `get_layers -constrained` returns, and in LibreLane 3.1.0rc1 that list
    runs past `RT_MAX_LAYER` to TopMetal1, which `LAYERS_RC` leaves at zero:
    keep `SIGNAL_WIRE_RC_LAYERS` and `CLOCK_WIRE_RC_LAYERS` set to Metal2-4.
    Check `14-openroad-dumprcvalues/resizer_values_after.rpt` after any change.
    LibreLane does not count slew violations as failures either: read the max
    slew list in the slow corner's `checks.rpt` (the SRAMs' tables stop at
    0.595 ns).
17. **LibreLane 3.1.0rc1 changed its defaults.** It synthesizes for delay
    (`DELAY 4`), which this floorplan cannot route (overflow 28,617 against
    630 with `AREA 0`); it roots the clock tree in `buf_16`; and its timing
    report between placement and routing stops with STA-0103 when `PNR_CORNERS`
    lists several corners. `src/config.json` pins the first two and removes the
    third, which only reports.
18. **A lane that starts sending forgets the unit it was receiving.** In half
    duplex the status register then says "hunting", so firmware for a clocked
    protocol must read the chip-select pin to know when a transaction ends.
19. **A lane whose transmit FIFO never runs dry is one endless unit.** A polite
    halt then waits for its 2 ms bound and is forced. Firmware that wants
    halts between characters sends each character as its own unit
    (`fw/hello`).
