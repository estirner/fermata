#!/bin/sh
# cap.sh COMMAND...: runs it on one CPU core at most, where systemd can
# enforce that (a laptop stays cool); otherwise just runs it (CI, containers).
if systemd-run --user --scope -q true >/dev/null 2>&1; then
    exec systemd-run --user --scope -p "CPUQuota=${CAP:-100}%" -q "$@"
fi
exec "$@"
