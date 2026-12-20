#!/bin/bash
#SBATCH --time=00:12:00
#SBATCH --nodes=1
#SBATCH --cpus-per-task=8
#SBATCH --job-name=aarch64-build
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/aarch64/env.sh"
as --version
gcc --version
cd "$W"
base=$HPC_RUN/apps/O3
mkdir -p "$base"
ln -sfn "$W/apps/O3/grace" "$base/grace"
echo "variant,program,words,text,loads,stores" > "$DATA/code.csv"
if (( $# == 0 )); then set -- stack pinned local; fi
for v in "$@"; do
    case $v in stack|pinned|local) ;; *) exit 2 ;; esac
    dir=$base/$v
    mkdir -p "$dir"
    for name in smoke probe panel hpl osu extra; do
        gzip -dc "hpc/aarch64/assembly/$v/$name.s.gz" > "$dir/$name.s"
        as --fatal-warnings -o "$dir/$name.o" "$dir/$name.s"
        case $name in
            probe|panel)
                gcc "${common[@]}" "hpc/probe/$name.c" "$dir/$name.o" -lm -o "$dir/$name"
                ;;
            *)
                driver=suite/src/driver.c
                if [[ $name == extra ]]; then driver=suite/src/extra.c; fi
                mpicc "${common[@]}" -D"TARGET_${name^^}" "$driver" suite/src/bridge.c \
                    "$dir/$name.o" "${blas[@]}" -lm -o "$dir/$name"
                ;;
        esac
        file "$dir/$name.o"
    done
    (cd "$dir"; sha256sum *.s *.o smoke probe panel hpl osu extra > binaries.sha256)
done
for v in grace stack pinned local; do
    dir=$base/$v
    (cd "$dir"; sha256sum --check binaries.sha256)
    for name in smoke probe panel hpl osu extra; do
        # Counts refer only to the generated object. Include pair and vector loads/stores.
        objdump -d "$dir/$name.o" | awk -v v="$v" -v n="$name" '
            $1 ~ /^[0-9a-f]+:$/ && $2 ~ /^[0-9a-f]{8}$/ {
                count++
                loads += $3 ~ /^ld/
                stores += $3 ~ /^st/
            }
            END { if (count<1) exit 1
                  print v "," n "," count "," count*4 "," loads+0 "," stores+0 }' >> "$DATA/code.csv"
    done
done
cat "$DATA/code.csv"
python3 -B hpc/aarch64/audit.py
echo "BUILD PASS"
