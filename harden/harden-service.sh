#!/bin/sh
# Start harden/harden.sh as the transient systemd user service fermata-harden,
# so the run outlives the shell that launched it (a run started from an agent's
# shell died at routing pass 63 of 64 on 2026-10-25). The run's output goes to
# runs/harden.log, which ends with a line "exit <status>"; the previous log is
# kept as runs/harden-<UTC timestamp>.log. FERMATA_CPUS (default 2) is handed
# to harden/docker-capped, which caps LibreLane's container.
#
# usage: harden/harden-service.sh [--dry-run] [TAG]
#
# TAG names the run directory, runs/TAG (default wokwi, replaced if it exists).
# --dry-run prints the systemd-run command instead of starting anything.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
UNIT=fermata-harden
CPUS=${FERMATA_CPUS:-2}
LOG="$ROOT/runs/harden.log"
# Runs in the service's WorkingDirectory ($ROOT); $? is harden.sh's status.
DRY=0
[ "${1-}" != --dry-run ] || { DRY=1; shift; }
TAG=${1:-wokwi}
case $TAG in
    -*|*[!A-Za-z0-9._-]*) echo "usage: $0 [--dry-run] [TAG]" >&2; exit 2 ;;
esac
CMD="./harden/harden.sh $TAG > runs/harden.log 2>&1; echo \"exit \$?\" >> runs/harden.log"

quote() {
    printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"
}

set -- systemd-run --user --unit "$UNIT" --collect \
    --description "Fermata hardening (harden/harden.sh)" \
    --property=WorkingDirectory="$ROOT" \
    --setenv=FERMATA_CPUS="$CPUS" \
    -- /bin/sh -c "$CMD"

if [ "$DRY" = 1 ]; then
    if [ -e "$LOG" ]; then
        echo "would move runs/harden.log to runs/harden-$(date -u +%Y-%m-%dT%H%M%SZ).log" >&2
    fi
    for a in "$@"; do quote "$a"; printf ' '; done
    echo
    exit 0
fi

state=$(systemctl --user is-active "$UNIT" 2>/dev/null || true)
case $state in
    active|activating|reloading)
        echo "refusing: systemd user unit $UNIT is $state" >&2
        echo "follow it with: tail -f $LOG  (or systemctl --user status $UNIT)" >&2
        exit 1
        ;;
esac

mkdir -p "$ROOT/runs"
if [ -e "$LOG" ]; then
    ts=$(date -u +%Y-%m-%dT%H%M%SZ)
    mv "$LOG" "$ROOT/runs/harden-$ts.log"
    echo "previous log kept as runs/harden-$ts.log"
fi

"$@"

echo "started $UNIT (FERMATA_CPUS=$CPUS), output in runs/harden.log"
cat <<EOF
follow:   tail -f runs/harden.log        (systemctl --user status $UNIT shows the container)
stop:     systemctl --user stop $UNIT    (this stops the service, not LibreLane's container)
          docker ps --filter ancestor=ghcr.io/librelane/librelane:3.1.0rc1
          docker stop <ID printed above>  (that container only, never another)
summarise: python3 harden/summary.py runs/$TAG
EOF
