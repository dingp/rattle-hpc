#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# From the root of the fork, stage a fresh shared run directory.
set -euo pipefail
umask 077
: "${1:?Pass a new shared run directory as the first argument}"
release=d91cb870694aa6e5b2aa913a13c3b4174a486ae1
if [[ ! -f hpc/arm/graphs/hpl.mid.gz ]]; then
    echo "Prepare the compiler inputs with hpc/arm/prepare-inputs.sh before staging." >&2
    exit 1
fi
mkdir "$1"
work=$(cd "$1" && pwd)
mkdir "$work/hpc" "$work/mid"
cp -R hpc/{arm,probe,hpl.py,mpi.py} "$work/hpc/"
if [[ -n ${BENCHMARK_ROOT:-} ]]; then
    mkdir "$work/suite"
    git -C "$BENCHMARK_ROOT" archive "$release" src tests build-reference.sh fetch-reference.sh | tar -C "$work/suite" -xf -
    mkdir "$work/suite/.deps"
    for archive in hpl-2.3.tar.gz osu-micro-benchmarks-7.5.3.tar.gz; do
        file="${REFERENCE_ARCHIVES:-$BENCHMARK_ROOT/.deps}/$archive"
        if [[ -f $file ]]; then cp "$file" "$work/suite/.deps/"; fi
    done
else
    git clone https://github.com/dingp/rattle-hpl-osu.git "$work/suite"
    git -C "$work/suite" checkout --detach "$release"
fi
cd "$work"
bash suite/fetch-reference.sh
for file in hpc/arm/graphs/*.mid.gz; do
    gzip -dc "$file" > "mid/$(basename "$file" .gz)"
done
grep -E '  (mid|hpc/probe|suite/src)/' hpc/arm/inputs.sha256 | sha256sum --check
echo 'Ready. Submit from' "$work"
