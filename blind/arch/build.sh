#!/bin/sh
# Build Fermata's ACT4 ELFs into arch/elfs/.
#
# The DUT is RV32EC machine-mode only: no interrupts, no trap vector, no
# memory-mapped console and no writable trap CSRs.  See arch/config/fermata/
# for the UDB configuration, link script and rvmodel_macros.h, and
# arch/MANIFEST.md for what is built and what is deliberately left out.
#
# Tools installed by this script (all under arch/tools/, all gitignored):
#   uv Python environment       arch/tools/venv
#   Ruby gems (UDB)             arch/tools/gems, arch/tools/bundle
#   Sail 0.16 reference model   arch/tools/sail
# The riscv-arch-test checkout is a shallow clone at arch/riscv-arch-test.
#
# Prerequisites already on PATH: git, curl, uv, ruby (>= 3.2), gem,
# clang/LLVM (>= 20), llvm-objdump, llvm-nm, systemd-run.

set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ARCH="$ROOT/arch"
RAT="$ARCH/riscv-arch-test"
CONFIG="$ARCH/config/fermata"
TOOLS="$ARCH/tools"
WORK="$ARCH/work"
VENV="$TOOLS/venv"
PYTHON=${PYTHON:-/usr/bin/python3.14}

for tool in git curl uv ruby gem clang llvm-objdump llvm-nm systemd-run; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    echo "build.sh: required tool not found: $tool" >&2
    exit 2
  fi
done

run_cpu() {
  systemd-run --user --scope -p CPUQuota=50% -q "$@"
}

# ---------------------------------------------------------------- checkout
if [ ! -d "$RAT/.git" ]; then
  mkdir -p "$ARCH"
  git clone --depth 1 https://github.com/riscv-non-isa/riscv-arch-test.git "$RAT"
fi

# ------------------------------------------------------------ Python (uv)
export UV_PROJECT_ENVIRONMENT="$VENV"
export UV_CACHE_DIR="$TOOLS/uv-cache"
export UV_PYTHON_DOWNLOADS=never
if [ ! -x "$VENV/bin/act" ]; then
  echo "build.sh: creating Python environment in $VENV"
  ( cd "$RAT" && uv sync --python "$PYTHON" )
fi

# ------------------------------------------------------------ Ruby (UDB)
# Use the pinned UDB gem data, not a local riscv-unified-db checkout.
unset UDB_ROOT UDB_LOCAL_PATH
export GEM_HOME="$TOOLS/gems"
export GEM_PATH="$TOOLS/gems"
export GEM_SPEC_CACHE="$TOOLS/gem-spec-cache"
export PATH="$TOOLS/gems/bin:$PATH"
export BUNDLE_PATH="$TOOLS/bundle"
export BUNDLE_APP_CONFIG="$TOOLS/bundle-config"
export BUNDLE_USER_CONFIG="$TOOLS/bundle-config"
export BUNDLE_USER_CACHE="$TOOLS/bundle-cache"

mkdir -p "$GEM_HOME" "$GEM_SPEC_CACHE" "$BUNDLE_APP_CONFIG" "$BUNDLE_USER_CACHE"
if [ ! -x "$TOOLS/gems/bin/bundle" ]; then
  echo "build.sh: installing bundler into $GEM_HOME"
  gem install bundler -v 4.0.24 --install-dir "$GEM_HOME" --no-document
fi
# Arch's ruby package does not ship the bundled erb gem; UDB needs it.
if ! gem list -i erb >/dev/null 2>&1; then
  echo "build.sh: installing erb into $GEM_HOME"
  gem install erb --install-dir "$GEM_HOME" --no-document
fi
ERB_LIB=$(ls -d "$GEM_HOME"/gems/erb-*/lib 2>/dev/null | tail -n 1 || true)
if [ -z "$ERB_LIB" ]; then
  echo "build.sh: erb gem installed but its lib directory was not found" >&2
  exit 2
fi
export RUBYLIB="$ERB_LIB${RUBYLIB:+:$RUBYLIB}"

if ! ( cd "$RAT/framework/src/act/data" && bundle check >/dev/null 2>&1 ); then
  echo "build.sh: installing UDB gems into $BUNDLE_PATH"
  ( cd "$RAT/framework/src/act/data" && bundle install )
fi

# UDB 0.1.18 has no E base-ISA extension.  The overlay in
# arch/config/fermata/udb/ext/E.yaml declares it; UDB reads overlays from its
# custom ISA path, named by the UDB config's `arch_overlay: fermata`.
UDB_CUSTOM=$( cd "$RAT/framework/src/act/data" && bundle exec ruby -e 'require "udb"; puts Udb.default_custom_isa_path' )
mkdir -p "$UDB_CUSTOM/fermata"
cp -R "$CONFIG/udb/." "$UDB_CUSTOM/fermata/"

# ------------------------------------------------------------- Sail 0.16
if [ ! -x "$TOOLS/sail/bin/sail_riscv_sim" ]; then
  echo "build.sh: downloading Sail 0.16 into $TOOLS/sail"
  mkdir -p "$TOOLS/sail"
  curl -sSL https://github.com/riscv/sail-riscv/releases/download/0.16/sail-riscv-Linux-x86_64.tar.gz \
    | tar xz -C "$TOOLS/sail" --strip-components=1
fi
export PATH="$TOOLS/sail/bin:$PATH"
export XDG_DATA_HOME="$TOOLS/share"

# ------------------------------------------------ generate and compile
# `testgen` only generates the CSV-driven extensions.  E is a handwritten ACT
# suite, so it is already present in the checkout and is not regenerated.
echo "build.sh: generating test sources"
( cd "$RAT" && run_cpu "$VENV/bin/covergroupgen" testplans -e E,Zca )
( cd "$RAT" && run_cpu "$VENV/bin/testgen" testplans -o tests -e E,Zca -j 2 )

# E-jal needs about 120 KB of instruction memory for its .p2align padding;
# Fermata's simulated instruction SRAM is 64 KB, so it is left out.
mkdir -p "$WORK"
rm -rf "$WORK/fermata/elfs"
echo "build.sh: compiling ELFs"
run_cpu "$VENV/bin/act" "$CONFIG/test_config.yaml" \
  --workdir "$WORK" \
  --test-dir "$RAT/tests" \
  --coverpoint-dir "$RAT/coverpoints" \
  --extensions E,Zca \
  --exclude E-jal \
  --jobs 2 \
  --clean-intermediates

mkdir -p "$ARCH/elfs"
find "$ARCH/elfs" -maxdepth 1 -type f -name '*.elf' -delete
find "$WORK/fermata/elfs" -type f -name '*.elf' -exec cp {} "$ARCH/elfs/" \;
count=$(find "$ARCH/elfs" -maxdepth 1 -type f -name '*.elf' | wc -l)
if [ "$count" -ne 64 ]; then
  echo "build.sh: expected 64 ELFs, got $count" >&2
  exit 1
fi
echo "build.sh: $count ELFs in $ARCH/elfs"
echo "build.sh: now run arch/check_ref.sh to prove them on Sail"
