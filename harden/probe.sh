#!/bin/sh
# A hardening probe from a saved synthesis state (runs/probe-synth/state.json,
# a link to a run's state_out.json; INPUT_STATE "none" starts from the RTL) as a
# systemd user unit fermata-probe<NAME>, in the container capped at 2 CPUs:
#   sh harden/probe.sh NAME CONFIG [LAST_STEP [FIRST_STEP INPUT_STATE]]
# (default: OpenROAD.Floorplan to OpenROAD.GlobalRouting from the synthesis state)
# Log in runs/probe<NAME>.log ("exit N" at its end), run in runs/probe<NAME>.
set -e
cd "$(dirname "$0")/.."
name=$1; cfg=$2; to=${3:-OpenROAD.GlobalRouting}; from=${4:-OpenROAD.Floorplan}
input=${5:-runs/probe-synth/state.json}
export PDK_ROOT=$HOME/.local/share/fermata/pdk-e73adb4
if [ "$input" = none ]; then in=; fr=; else in="-i $input"; fr="--from $from"; fi
mkdir -p "runs/probe$name"
systemctl --user reset-failed "fermata-probe$name" 2>/dev/null || true
systemd-run --user --unit "fermata-probe$name" --working-directory="$PWD" -E PDK_ROOT="$PDK_ROOT" \
    -E PATH="$PWD/.venv-tt31/bin:$PATH" -E LIBRELANE_CONTAINER_ENGINE="$PWD/harden/docker-capped" \
    sh -c "python -m librelane --pdk-root $PDK_ROOT --docker-no-tty --dockerized --pdk ihp-sg13cmos5l --manual-pdk \
      --run-tag probe$name --force-run-dir runs/probe$name --hide-progress-bar $fr --to $to \
      $in $cfg > runs/probe$name.log 2>&1; echo exit \$? >> runs/probe$name.log"
