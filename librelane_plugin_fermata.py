"""LibreLane plugin for Fermata's hardening.

LibreLane imports every module on its Python path whose name starts with
`librelane_plugin_`; `tt_tool.py --harden` runs it from this directory, so
the plugin needs no installation. `src/config.json` puts its steps into the
flow, after GeneratePDN, after detailed placement, and in place of LibreLane's
IR-drop report:

    "meta": {"substituting_steps": {"+OpenROAD.GeneratePDN": "Fermata.SramStripes",
                                    "+OpenROAD.DetailedPlacement": "Fermata.ImprovePlacement",
                                    "OpenROAD.IRDropReport": "Fermata.IRDropReport"}}
"""
import json as _json
import os
import re as _re
import subprocess as _subprocess
import sys as _sys
import types as _types

import librelane.steps.netgen as _netgen
from librelane.common import TclUtils
from librelane.config import Variable
from librelane.state import DesignFormat
from librelane.steps import Step
from librelane.steps.odb import OdbpyStep
from librelane.steps.openroad import DetailedPlacement as _DetailedPlacement
from librelane.steps.openroad import IRDropReport as _IRDropReport

HERE = os.path.dirname(os.path.abspath(__file__))


@Step.factory.register()
class SramStripes(OdbpyStep):
    """harden/fermata_pdn.py: power stripes on the SRAM macros' own supply columns."""
    id = "Fermata.SramStripes"
    name = "Power Stripes on SRAM Columns"

    config_vars = [
        Variable("FERMATA_SRAM_PICK", int, "Use every N-th VPWR column of each SRAM macro.", default=3),
    ]

    def get_script_path(self):
        return os.path.join(HERE, "harden", "fermata_pdn.py")

    def get_command(self):
        return super().get_command() + ["--pick", str(self.config["FERMATA_SRAM_PICK"])]


@Step.factory.register()
class ImprovePlacement(_DetailedPlacement):
    """harden/improve.tcl: shorter wires by moving and swapping legally placed cells."""
    id = "Fermata.ImprovePlacement"
    name = "Improve Detailed Placement"

    def get_script_path(self):
        return os.path.join(HERE, "harden", "improve.tcl")


@Step.factory.register()
class IRDropReport(_IRDropReport):
    """LibreLane's power-grid check and IR-drop report, with the SRAMs' supply gaps open.

    harden/sram_gaps.py explains why, and opens a gap only where the macro's real layout is empty.
    """
    id = "Fermata.IRDropReport"
    name = "IR Drop Report (SRAM supply gaps open)"

    inputs = [DesignFormat.DEF, DesignFormat.SPEF]

    def get_script_path(self):
        return os.path.join(HERE, "harden", "irdrop.tcl")

    def prepare_env(self, env, state):
        env = super().prepare_env(env, state)
        out = os.path.join(self.step_dir, "lef")
        files = [str(f) for m in self.config["MACROS"].values() for f in (m.lef[0], m.gds[0])]
        log = _subprocess.run([_sys.executable, os.path.join(HERE, "harden", "sram_gaps.py"), out, *files],
                              check=True, capture_output=True, text=True).stdout
        with open(os.path.join(self.step_dir, "sram_gaps.log"), "w") as f:
            f.write(log)
        env["MACRO_LEFS"] = TclUtils.join(os.path.join(out, os.path.basename(f)) for f in files[::2])
        return env


# netgen writes the SRAM pin names VDD!, VSS! and VDDARRAY! into its LVS JSON
# as "\VDD!", an invalid JSON escape, and LibreLane's LVS step dies in
# json.loads. The same repair as WilliamZhang20/protocol-emulator and Ken
# Pettit's ihp-um-janestreet-prism (both Apache-2.0).
_BAD_ESCAPE = _re.compile(r'\\(\\|[^"\\/bfnrtu])')


def _loads(s, *args, **kwargs):
    try:
        return _json.loads(s, *args, **kwargs)
    except _json.JSONDecodeError:
        fixed = _BAD_ESCAPE.sub(lambda m: '\\\\' if m.group(1) == '\\' else '\\\\' + m.group(1), s)
        return _json.loads(fixed, *args, **kwargs)


_netgen.json = _types.SimpleNamespace(loads=_loads, load=_json.load, dumps=_json.dumps, dump=_json.dump,
                                      JSONDecodeError=_json.JSONDecodeError)
