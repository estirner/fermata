#!/bin/sh
# Prove every ELF in arch/elfs on the Sail reference model.
#
# Fermata has no trap vector, so Sail cannot let an ebreak retire.  Each ELF
# exports fermata_halt_pass at the instruction immediately before its ebreak;
# Sail is stopped there, after the store of 1 to 0x0000_FFF0.  The data SRAM
# image dumped at the end is then checked at 0x0000_FFF0.

set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
ARCH="$ROOT/arch"
CONFIG="$ARCH/config/fermata"
ELF_DIR="$ARCH/elfs"
SAIL=${SAIL:-"$ARCH/tools/sail/bin/sail_riscv_sim"}
NM=${NM:-$(command -v llvm-nm || true)}
OBJDUMP=${OBJDUMP:-$(command -v llvm-objdump || true)}

if [ ! -x "$SAIL" ]; then
  echo "check_ref.sh: Sail not found at $SAIL (run arch/build.sh first)" >&2
  exit 2
fi
if [ -z "$NM" ] || [ ! -x "$NM" ]; then
  echo "check_ref.sh: llvm-nm not found" >&2
  exit 2
fi
if [ -z "$OBJDUMP" ] || [ ! -x "$OBJDUMP" ]; then
  echo "check_ref.sh: llvm-objdump not found" >&2
  exit 2
fi
if [ ! -d "$ELF_DIR" ] || ! ls "$ELF_DIR"/*.elf >/dev/null 2>&1; then
  echo "check_ref.sh: no ELFs in $ELF_DIR (run arch/build.sh first)" >&2
  exit 2
fi

run_cpu() {
  if command -v systemd-run >/dev/null 2>&1; then
    systemd-run --user --scope -p CPUQuota=50% -q "$@"
  else
    "$@"
  fi
}

TMP=$(mktemp -d "${TMPDIR:-/tmp}/fermata-ref.XXXXXX")
trap 'rm -rf "$TMP"' EXIT INT TERM

passed=0
total=0
failed=''

for elf in "$ELF_DIR"/*.elf; do
  total=$((total + 1))
  name=$(basename "$elf" .elf)
  halt=$("$NM" "$elf" | awk '$3 == "fermata_halt_pass" { print $1; exit }')
  entry=$("$NM" "$elf" | awk '$3 == "rvtest_entry_point" { print $1; exit }')
  if [ -z "$halt" ] || [ -z "$entry" ]; then
    echo "FAIL $name: missing fermata_halt_pass or rvtest_entry_point symbol"
    failed="$failed $name"
    continue
  fi
  if [ $((0x$entry)) -ne 65536 ]; then
    echo "FAIL $name: entry point 0x$entry, want 0x00010000"
    failed="$failed $name"
    continue
  fi
  # The stop PC must be the ebreak itself, not some address that happens to
  # compare equal.
  if ! "$OBJDUMP" -d --start-address="0x$halt" --stop-address="$((0x$halt + 4))" "$elf" \
        | grep -q 'ebreak'; then
    echo "FAIL $name: fermata_halt_pass is not an ebreak"
    failed="$failed $name"
    continue
  fi

  dump="$TMP/$(basename "$elf" .elf)"
  mkdir -p "$dump"
  log="$TMP/$name.log"
  if ! run_cpu "$SAIL" \
        --config "$CONFIG/sail.json" \
        --dump-memory "$dump/mem" \
        --stop-at-pc "0x$halt" \
        --inst-limit 50000000 \
        "$elf" >"$log" 2>&1; then
    echo "FAIL $name: Sail did not reach fermata_halt_pass"
    sed -n '1,5p' "$log" | sed 's/^/    /'
    failed="$failed $name"
    continue
  fi

  image="$dump/mem.0x0.bin"
  if [ ! -f "$image" ]; then
    echo "FAIL $name: Sail did not dump the data SRAM"
    failed="$failed $name"
    continue
  fi

  result=$(od -An -tx1 -j 65520 -N4 "$image" | tr -d ' \n')
  if [ "$result" = "01000000" ]; then
    echo "PASS $name"
    passed=$((passed + 1))
  else
    echo "FAIL $name: 0x0000fff0 bytes = $result (want 01000000)"
    failed="$failed $name"
  fi
done

echo "SUMMARY $passed/$total"
if [ -n "$failed" ]; then
  echo "FAILED:$failed"
  exit 1
fi
exit 0
