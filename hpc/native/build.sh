#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Build the dialect driver with the same Rattle grammar as the parser test.
set -euo pipefail
dir=${1:?Pass an absolute or relative output directory}
python3 -B hpc/native/syntax.py "$dir"
sed '/^fn main() {/,$d' "$dir/lib.rs" > "$dir/driver.rs"
cat hpc/native/driver.rs >> "$dir/driver.rs"
"${RUSTC:-rustc}" --edition=2024 --crate-name rattle_arm -O "$dir/driver.rs" -o "$dir/rattle-arm"
