#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Install locally generated compiler inputs, never job logs or measurements.
set -euo pipefail
umask 077
cd "$(dirname "$0")/../.."
mode=${1:?Choose mid, direct or variants}
folder=${2:?Pass the absolute path to the corresponding compiler export}
[[ $folder == /* && -d $folder ]] || { echo "Expected an absolute export directory" >&2; exit 2; }
programs=(smoke hpl osu extra probe panel)
case "$mode" in
    mid)
        # Only the reviewed graphs have defined ABI bindings.
        for program in "${programs[@]}"; do
            expected=$(awk -v f="mid/$program.mid" '$2 == f {print $1}' hpc/arm/inputs.sha256)
            actual=$(sha256sum "$folder/$program.mid")
            if [[ ${actual%% *} != "$expected" ]]; then
                echo "Unexpected Mid input for $program" >&2
                exit 1
            fi
        done
        mkdir -p hpc/arm/graphs
        for program in "${programs[@]}"; do
            gzip -9nc "$folder/$program.mid" > "hpc/arm/graphs/$program.mid.gz"
        done ;;
    direct)
        for program in "${programs[@]}"; do
            gzip -dc "hpc/arm/graphs/$program.mid.gz" | cmp "$folder/$program.input" -
            for allocation in stack pinned local; do
                test -s "$folder/$allocation/$program.s"
                mkdir -p "hpc/aarch64/assembly/$allocation"
                gzip -9nc "$folder/$allocation/$program.s" > "hpc/aarch64/assembly/$allocation/$program.s.gz"
            done
        done ;;
    variants)
        mkdir -p hpc/aarch64/graphs
        for variant in panel gpu; do
            gzip -t "$folder/$variant.mid.gz"
            cp "$folder/$variant.mid.gz" hpc/aarch64/graphs/
        done ;;
    *) echo "Choose mid, direct or variants" >&2; exit 2 ;;
esac
