#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Prepare a new shared directory from the fork root. No private scheduler values.
set -euo pipefail
umask 077
: "${1:?Provide a new shared destination}"
if [[ ! -f hpc/aarch64/assembly/local/hpl.s.gz ]]; then
    echo "Prepare direct assembly with hpc/arm/prepare-inputs.sh before staging." >&2
    exit 1
fi
bash hpc/arm/stage.sh "$1"
work=$(cd "$1" && pwd)
cp -R hpc/{native,scale,aarch64} "$work/hpc/"
git archive --format=tar.gz HEAD ':(glob)rattle/compiler/**/src/**/*.rt' \
    ':(exclude,glob)rattle/compiler/**/tests/**' > "$work/grammar.tar.gz"
# Preserve the linked syntax modules as ordinary files in the run directory.
tar -chf - rattle/compiler/syntax/src rattle/compiler/base/src/{item,name,span,source}.rt \
    rattle/compiler/limits/src/lib.rt rattle/compiler/backend/{x86/machine,codegen/optimizing/ir/{mid,ids},codegen/common/graph}/src/lib.rt |
    tar -xf - -C "$work"
cd "$work"
mkdir -p arm-rust
cd arm-rust
# SHA256 digests from the Rust 1.92.0 release manifest.
cat > rust.sha256 <<'HASHES'
7c8706fad4c038b5eacab0092e15db54d2b365d5f3323ca046fe987f814e7826  rustc-1.92.0-aarch64-unknown-linux-gnu.tar.xz
ce2ab42c09d633b0a8b4b65a297c700ae0fad47aae890f75894782f95be7e36d  rust-std-1.92.0-aarch64-unknown-linux-gnu.tar.xz
HASHES
while read -r hash file; do
    if [[ -n ${RUST_ARCHIVES:-} ]]; then
        cp "$RUST_ARCHIVES/$file" .
    else
        curl -fLsS --retry 2 -o "$file" "https://static.rust-lang.org/dist/2025-12-11/$file"
    fi
done < rust.sha256
sha256sum -c rust.sha256
echo 'Ready to submit from' "$work"
