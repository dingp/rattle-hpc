#!/bin/bash
#SBATCH --time=00:06:00
#SBATCH --nodes=1
#SBATCH --cpus-per-task=8
#SBATCH --job-name=arm-tools
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/scale/env.sh"
cd "$W/arm-rust"
sha256sum -c rust.sha256
work=$(mktemp -d /tmp/scale-tools.XXXXXXXX)
for pkg in rustc rust-std; do
    name="$pkg-1.92.0-aarch64-unknown-linux-gnu"
    tar -C "$work" -xf "$name.tar.xz"
    "$work/$name/install.sh" --prefix="$W/toolchain" --disable-ldconfig
done
"$W/toolchain/bin/rustc" -vV
"$W/toolchain/bin/rustc" --print target-cpus | grep -F neoverse-v2
echo 'TOOLCHAIN PASS'
