#!/bin/bash
#SBATCH --constraint=cpu
#SBATCH --account=__SLURM_ACCOUNT__
#SBATCH --qos=__SLURM_CPU_QOS__
#SBATCH --nodes=1
#SBATCH --time=00:28:00
#SBATCH --job-name=rt-antt
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
cd "$SLURM_SUBMIT_DIR"
source hpc/env.sh
ulimit -s 65536
stage=$(mktemp -d /tmp/rattle-stage.XXXXXXXX)
git archive "$base" | tar -xf - -C "$stage"
cd "$stage/rattle"
source bootstrap/steps.sh
export ANTT_CACHE_DIR=$PWD/build/stage1/antt-cache
export CARGO_NET_OFFLINE=true
rustc -V
date -u
build_antt --offline --jobs 48 --config profile.release.lto=false --config profile.release.codegen-units=16
generate_sources
cat build/compiler/cli/source-hash/src/lib.rt
tar -cf "$HPC_RUN/inputs.tar.tmp" build/compiler build/cargo/release/antt
mv "$HPC_RUN/inputs.tar.tmp" "$HPC_RUN/inputs.tar"
date -u
