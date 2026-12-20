# SPDX-License-Identifier: Apache-2.0
# Source from the root of the fork. Keep compiler and Cargo work out of the checkout.
: "${HPC_RUN:?Set HPC_RUN to a new absolute directory in scratch, without spaces}"
[[ $HPC_RUN = /* && $HPC_RUN != *[[:space:]]* ]] || exit 2
export CARGO_HOME="$HPC_RUN/cargo" RUSTUP_HOME="$HPC_RUN/rustup"
export RUSTUP_TOOLCHAIN=nightly-2026-08-15
export PATH="$RUSTUP_HOME/toolchains/$RUSTUP_TOOLCHAIN-x86_64-unknown-linux-gnu/bin:$PATH"
base=3237c1496bb7566637d2bacf51c67d8c984d4e56
gain=compiler/backend/codegen/optimizing/passes/vector/src/wide/gain.rt
