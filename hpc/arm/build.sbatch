#!/bin/bash
#SBATCH --time=00:25:00
#SBATCH --nodes=1
#SBATCH --cpus-per-task=64
#SBATCH --job-name=arm-build
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
source "$SLURM_SUBMIT_DIR/hpc/arm/target.sh"

# All variants consume exactly the same translation of the captured Mid.
case ${1:-main} in
    main) src=generated ;;
    convert) src=converted ;;
    *) exit 2 ;;
esac
if [[ $src == converted ]]; then
    CC='gcc -mcpu=neoverse-v2' python3 -B hpc/arm/test_convert.py
    python3 -B hpc/arm/emit.py mid converted --ucvtf
    cmp generated/probe.c converted/probe.c
    cmp generated/panel.c converted/panel.c
else
    python3 -B hpc/arm/emit.py mid generated
fi
programs=(smoke hpl osu extra probe panel)
common=(-std=gnu11 -ffp-contract=off -fno-strict-aliasing -pthread)
logs=app-logs
mkdir -p "$logs" apps
gcc --version
mpicc --version
pkg-config --modversion openblas
includes=$(pkg-config --cflags openblas)
libraries=$(pkg-config --libs openblas)
read -r -a blas_includes <<< "$includes"
read -r -a blas_libs <<< "$libraries"
sha256sum mid/*.mid "$src"/*.c suite/src/{driver,bridge,extra}.c \
    hpc/probe/{probe,panel}.c > "apps/$src.sha256"

build_variant() {
    local pair=$1 variant=$2 out=apps/$1/$2
    local name driver report
    local -a opt target adapter link_flags
    case $pair in
        O[0123]) opt=("-$pair") ;;
        lto) opt=(-O3 -flto) ;;
        *) return 2 ;;
    esac
    case $variant in
        generic) target=(-march=armv8-a -mtune=generic) ;;
        grace|convert) target=(-mcpu=neoverse-v2) ;;
        nosve) target=(-mcpu=neoverse-v2+nosve) ;;
        novec) target=(-mcpu=neoverse-v2 -fno-tree-vectorize) ;;
        *) return 2 ;;
    esac
    # Only the generated code varies within a level. LTO must target the
    # same CPU in every translation unit and during final code generation.
    adapter=(-mcpu=neoverse-v2)
    if [[ $pair == lto ]]; then adapter=("${target[@]}"); fi
    mkdir -p "$out"
    set -x
    for name in "${programs[@]}"; do
        report="-fopt-info-vec-optimized=$out/$name.vec"
        : > "$out/$name.vec"
        gcc "${common[@]}" "${opt[@]}" "${target[@]}" "$report" \
            -c "$src/$name.c" -o "$out/$name.o"
        link_flags=("${common[@]}" "${opt[@]}" "${adapter[@]}")
        # LTO makes most vectorization decisions during the final link.
        if [[ $pair == lto ]]; then link_flags+=("$report"); fi
        case $name in
            probe|panel)
                gcc "${link_flags[@]}" "hpc/probe/$name.c" "$out/$name.o" -lm -o "$out/$name"
                ;;
            smoke|hpl|osu|extra)
                driver=suite/src/driver.c
                if [[ $name == extra ]]; then driver=suite/src/extra.c; fi
                mpicc "${link_flags[@]}" "${blas_includes[@]}" -D"TARGET_${name^^}" \
                    "$driver" suite/src/bridge.c "$out/$name.o" "${blas_libs[@]}" -lm -o "$out/$name"
                ;;
        esac
        (cd "$out" && objdump -d "$name" > "$name.asm")
    done
    cd "$out"
    sha256sum "${programs[@]}" > binaries.sha256
    sha256sum --check binaries.sha256
}

if [[ $src == converted ]]; then
    (build_variant O3 convert) > "$logs/O3-convert.log" 2>&1
    python3 -B hpc/arm/assembly.py
    exit 0
fi

# One worker per (level, target). Collect every status even if one build fails.
keys=()
declare -A pids
for pair in O0 O1 O2 O3 lto; do
    variants=(generic grace)
    if [[ $pair == O3 ]]; then variants+=(nosve novec); fi
    for variant in "${variants[@]}"; do
        key=$pair-$variant
        keys+=("$key")
        build_variant "$pair" "$variant" > "$logs/$key.log" 2>&1 &
        pids[$key]=$!
    done
done
status=0
for key in "${keys[@]}"; do
    if wait "${pids[$key]}"; then
        echo "$key PASS"
    else
        echo "$key FAILED" >&2
        tail -n 40 "$logs/$key.log" >&2
        status=1
    fi
done
exit "$status"
