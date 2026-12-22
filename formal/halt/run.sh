#!/bin/sh
# Proof 1, the core's part: a hart with a halt pending and its bound expired is
# halted within 8 clocks, whatever it runs and whatever its resources say
# (unbounded, abc pdr), with a cover showing the condition is reachable.
set -e
cd "$(dirname "$0")"
export PATH="$HOME/.local/share/fermata/oss-cad-suite/bin:$PATH"    # or wherever it is on the PATH
cap=../cap.sh
$cap sby -f halt.sby prove & prove=$!       # one core each, at the same time;
$cap sby --prefix cov -f halt.sby cover     # the prefix keeps their status files apart
wait $prove
