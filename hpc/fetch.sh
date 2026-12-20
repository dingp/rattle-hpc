#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Fetch dependencies on a node with network access. No personal rustup config is changed.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
module load rust/stable
source hpc/env.sh
mkdir -p "$HPC_RUN"
rustup toolchain install "$RUSTUP_TOOLCHAIN" --profile minimal --target x86_64-unknown-linux-musl --no-self-update
cd antt
cargo fetch --locked --target x86_64-unknown-linux-musl
