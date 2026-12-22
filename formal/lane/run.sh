#!/bin/sh
# Proof 2 for both lanes (docs/verification.md section 5): parked from a
# safepoint, with no bus writes, a lane starts only reply words and pushes no
# received word; unbounded (abc pdr), seconds each. The covers show the window
# opens and, on lane 0, a prepared reply starts inside it. Needs the OSS CAD Suite.
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/share/fermata/oss-cad-suite/bin:$PATH"    # or wherever it is on the PATH
for t in lane0 lane1 cover0 cover1; do
    ../cap.sh sby -f park.sby "$t"
done
