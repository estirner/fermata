#!/bin/sh
# W checks a jalr's target and a load's region from rs1 and the low half's
# carry instead of from a registered 32-bit address: equal to the full
# address's for every reachable and unreachable state (induction), at the
# chip's address widths and the architecture tests'. Needs the OSS CAD Suite.
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/share/fermata/oss-cad-suite/bin:$PATH"    # or wherever it is on the PATH
../cap.sh sby -f addr.sby
