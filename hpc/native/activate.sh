#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Source in an Arm compute allocation after completing the staged builds.
activate_rattle_grace_build() {
    local work path
    work=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd) || return 1
    if [[ $(uname -m) != aarch64 ]]; then
        echo "Use the AArch64 compute node to run this build." >&2
        return 1
    fi
    for path in scale/compiler/rattle-arm scale/compiler/rattle-parse \
                scale/mid-compiler/rattle-mid toolchain/bin/rustc; do
        if [[ ! -x $work/$path ]]; then
            echo "Missing $path. Run the staged build steps first." >&2
            return 1
        fi
    done
    export RATTLE_WORK="$work" BENCHMARK_ROOT="$work/suite"
    export PATH="$work/scale/compiler:$work/scale/mid-compiler:$work/toolchain/bin:$PATH"
    export RUSTC="$work/toolchain/bin/rustc"
}
activate_rattle_grace_build
