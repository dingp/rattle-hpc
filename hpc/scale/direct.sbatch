#!/bin/bash
#SBATCH --time=00:12:00
#SBATCH --nodes=1
#SBATCH --cpus-per-task=16
#SBATCH --job-name=arm-mid
# SPDX-License-Identifier: Apache-2.0
source "$SLURM_SUBMIT_DIR/hpc/scale/env.sh"
dir="$SCALE/mid-compiler"
python3 -B hpc/native/selector.py "$dir"
file "$dir/rattle-mid"
dest=$SCALE/apps/local
mkdir -p "$dest"
echo 'program,allocation,assembly_sha256,identical' > "$DATA/native-assembly.csv"
for name in smoke hpl osu extra probe panel; do
    for alloc in stack pinned local; do
        file="$dir/$name-$alloc.s"
        "$dir/rattle-mid" "$name" "mid/$name.mid" "$alloc" > "$file"
        gzip -dc "hpc/aarch64/assembly/$alloc/$name.s.gz" | cmp "$file" -
        hash=$(sha256sum "$file")
        echo "$name,$alloc,${hash%% *},yes" >> "$DATA/native-assembly.csv"
    done
    as --fatal-warnings -o "$dest/$name.o" "$dir/$name-local.s"
    if [[ $name == probe || $name == panel ]]; then
        gcc "${common[@]}" "hpc/probe/$name.c" "$dest/$name.o" -lm -o "$dest/$name"
    else
        driver=suite/src/driver.c
        if [[ $name == extra ]]; then driver=suite/src/extra.c; fi
        mpicc "${common[@]}" -D"TARGET_${name^^}" "$driver" suite/src/bridge.c \
            "$dest/$name.o" "${blas[@]}" -lm -o "$dest/$name"
    fi
done
if "$dir/rattle-mid" osu mid/hpl.mid local > "$dir/reject.s"; then exit 1; fi
cd "$dest"
sha256sum smoke hpl osu extra probe panel > binaries.sha256
file hpl osu
echo "ARM SELECTOR PASS"
