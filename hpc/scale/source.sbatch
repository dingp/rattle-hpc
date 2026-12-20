#!/bin/bash
#SBATCH --time=00:14:00
#SBATCH --nodes=1
#SBATCH --cpus-per-task=24
#SBATCH --job-name=arm-source
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/scale/env.sh"
dir=$SCALE/compiler
rustc -vV
bash hpc/native/build.sh "$dir"
file "$dir/rattle-arm"
"$dir/rattle-parse" suite/src/*.rt hpc/probe/*.rt hpc/aarch64/{a64,branch,select}.rt
python3 -B hpc/arm/emit.py mid "$SCALE/generated-$SLURM_JOB_ID"
for variant in dialect grace; do
    dest=$SCALE/apps/$variant
    mkdir -p "$dest"
    for name in smoke osu hpl extra probe panel; do
        driver=suite/src/driver.c
        src=suite/src/$name.rt
        case "$name" in
            probe|panel) src=hpc/probe/$name.rt; driver=hpc/probe/$name.c ;;
            extra) driver=suite/src/extra.c ;;
        esac
        if [[ $variant == dialect ]]; then
            obj="$dest/lib$name.a"
            "$dir/rattle-arm" staticlib "$src" "$obj"
        else
            obj="$dest/$name.o"
            gcc "${common[@]}" -c "$SCALE/generated-$SLURM_JOB_ID/$name.c" -o "$obj"
        fi
        case "$name" in
            probe|panel) gcc "${common[@]}" "$driver" "$obj" -ldl -lm -o "$dest/$name" ;;
            *) mpicc "${common[@]}" -D"TARGET_${name^^}" "$driver" suite/src/bridge.c "$obj" "${blas[@]}" -ldl -lm -o "$dest/$name" ;;
        esac
    done
    file "$dest/hpl" "$dest/osu"
    (cd "$dest"; sha256sum smoke probe panel hpl osu extra > binaries.sha256)
done
echo 'SOURCE PASS'
