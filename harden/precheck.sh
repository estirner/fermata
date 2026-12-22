#!/bin/sh
# Tiny Tapeout's own precheck (tt-support-tools main, as tt-gds-action@ttihp27a
# runs it) on a hardened GDS: harden/precheck.sh GDS LEF [NETLIST] [OUT_DIR]
# Everything runs in the container of harden/precheck/Dockerfile, so the host
# needs no Nix. PDK and tools: ~/.local/share/fermata (BUILD.md). The result is
# OUT_DIR/reports/results.md; the exit status is precheck's.
set -e
cd "$(dirname "$0")/.."
gds=$(realpath "$1"); lef=$(realpath "$2"); out=${4:-runs/precheck}
top=tt_um_estirner_fermata
share=$HOME/.local/share/fermata
tools=$share/tt-support-tools-main pdk=$share/pdk-e73adb4 image=fermata-precheck:ttihp27a
if ! docker image inspect $image >/dev/null 2>&1; then
    ctx=$(mktemp -d)
    cp harden/precheck/Dockerfile "$tools/precheck/default.nix" "$tools/precheck/requirements.txt" "$ctx"
    docker build -t $image "$ctx"
fi
mkdir -p "$out/tt_submission"
out=$(realpath "$out")
cp info.yaml "$out/"
cp "$gds" "$out/tt_submission/$top.gds"
cp "$lef" "$out/tt_submission/$top.lef"
[ -z "$3" ] || cp "$3" "$out/tt_submission/$top.v"
rm -rf "$out/tools" && cp -r "$tools" "$out/tools"
docker run --rm --cpus=2 --name fermata-precheck -v "$out:/work" -v "$pdk:/pdk:ro" \
    -e PDK_ROOT=/pdk -e PDK=ihp-sg13cmos5l -w /work/tools/precheck $image \
    nix-shell /env/default.nix --run "python precheck.py --gds /work/tt_submission/$top.gds --tech ihp-sg13cmos5l; s=\$?; cp -r reports /work/; chown -R $(id -u):$(id -g) /work; exit \$s"
