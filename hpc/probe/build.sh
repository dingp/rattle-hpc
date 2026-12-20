#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0

# Run from the fork root against the core artifacts for this compiler.
set -euo pipefail
if [[ $# -lt 2 || $# -gt 3 || $1 != /* || $2 != /* ]]; then
    echo "Usage: bash hpc/probe/build.sh /path/to/rattle /path/to/core-build [probe|panel]" >&2
    exit 2
fi
compiler=$1
dest=$2
name=${3:-probe}
[[ $name == probe || $name == panel ]]
out=$dest/$name

probe_step() {
    local step=$1 output=$2
    shift 2
    "$compiler" "$step" --library-crates core --crate-name "$name" --output "$output" "$@"
}

probe_step bodies "$out.bodies" --interface "$dest/core.interface" \
    --codegen-interface "$dest/core.codegen-interface" "hpc/probe/$name.rt"
probe_step object "$out.object" -O3 --notes "$out.bodies" "$dest/core.rtg"
probe_step imports "$out.imports.o" "$dest/core.object" "$out.object"
gcc -std=c11 -pthread -O3 -Wall -Wextra -Werror "hpc/probe/$name.c" "$out.imports.o" -o "$out.image"
probe_step link "$out" --unproved --image "$out.image" --foreign-stack 4194304 \
    "$dest/core.object" "$out.object"
chmod +x "$out"
