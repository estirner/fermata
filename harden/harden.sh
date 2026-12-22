#!/bin/sh
# Harden Fermata locally with Tiny Tapeout's tools, as tt-gds-action@ttihp27a
# does in CI: tt-support-tools (main) at ./tt, IHP-Open-PDK e73adb4 at
# $PDK_ROOT, LibreLane 3.1.0rc1 in .venv-tt31, its Docker image.
#   harden/harden.sh [TAG]       the run goes to runs/TAG (default wokwi)
# FERMATA_CPUS caps the container (default 2).
# LibreLane runs with tt_tool.py's own command line: `tt_tool.py --harden`
# needs this directory to be the root of a git repository with a remote, for
# the run's commit record only.
set -e
cd "$(dirname "$0")/.."
tag=${1:-wokwi}
export PDK_ROOT="${PDK_ROOT:-$HOME/.local/share/fermata/pdk-e73adb4}" PDK=ihp-sg13cmos5l
export PATH="$PWD/.venv-tt31/bin:$PATH" LIBRELANE_CONTAINER_ENGINE="$PWD/harden/docker-capped"
python tt/tt_tool.py --create-user-config --pdk $PDK           # also writes src/config_merged.json
rm -rf "runs/$tag" && mkdir -p "runs/$tag"
python -m librelane --pdk-root "$PDK_ROOT" --docker-no-tty --dockerized --pdk $PDK --manual-pdk \
    --run-tag "$tag" --force-run-dir "runs/$tag" --hide-progress-bar src/config_merged.json
[ "$tag" != wokwi ] || python tt/tt_tool.py --print-stats --pdk $PDK
