# Hazard3 debug module and JTAG transport

Unmodified copies from https://github.com/Wren6991/Hazard3 at commit
8af992930f71a69b0e06c38734c1094f41a05ca0 (`hdl/debug/`), by Luke Wren,
Apache-2.0 (`LICENSE`): the debug module (`hazard3_dm.v`, specification
0.13.2), the JTAG transport (`hazard3_jtag_dtm.v`, `hazard3_jtag_dtm_core.v`)
and the clock-crossing pieces they use. Fermata's core (`../fermata_core.v`)
implements the hart side of the module's interface.
