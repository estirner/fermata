# Tiny Tapeout's cocotb test: `make` runs it on the RTL, `GATES=yes make` on
# the hardened netlist (gate_level_netlist.v here, and PDK_ROOT set).
SIM ?= icarus
FST ?= -fst
TOPLEVEL_LANG ?= verilog
SRC_DIR = $(PWD)/../src
PROJECT_SOURCES = project.v fermata_soc.v fermata_core.v fermata_rvc.v fermata_crc.v fermata_io.v fermata_pins.v \
	fermata_lane.v $(addprefix hazard3/,hazard3_dm.v hazard3_jtag_dtm.v hazard3_jtag_dtm_core.v \
	hazard3_apb_async_bridge.v hazard3_reset_sync.v hazard3_sync_1bit.v)

# IHP's simulation models of the SRAM macros (Apache-2.0, from IHP-Open-PDK)
VERILOG_SOURCES += $(wildcard $(PWD)/sram/*.v)
COMPILE_ARGS += -DFUNCTIONAL

ifneq ($(GATES),yes)
SIM_BUILD = sim_build/rtl
VERILOG_SOURCES += $(addprefix $(SRC_DIR)/,$(PROJECT_SOURCES))
else
SIM_BUILD = sim_build/gl
COMPILE_ARGS += -DGL_TEST -DSIM
PDK ?= ihp-sg13cmos5l
PDK_CELL_PREFIX = $(patsubst ihp-%,%,$(PDK))
STDCELL = $(PDK_ROOT)/$(PDK)/libs.ref/$(PDK_CELL_PREFIX)_stdcell/verilog
VERILOG_SOURCES += $(wildcard $(STDCELL)/$(PDK_CELL_PREFIX)_udp.v) $(STDCELL)/$(PDK_CELL_PREFIX)_stdcell.v
VERILOG_SOURCES += $(PWD)/gate_level_netlist.v
endif

VERILOG_SOURCES += $(PWD)/../sim/jtag_player.v $(PWD)/tb.v
TOPLEVEL = tb
COCOTB_TEST_MODULES = test

include $(shell cocotb-config --makefiles)/Makefile.sim

# The program the test loads, from fw/hello (needs clang with the RISC-V target, lld and llvm)
program:
	../fw/build.sh ../fw/hello
	python3 ../fw/elf2words.py ../fw/hello/fw.elf > program.txt
.PHONY: program
