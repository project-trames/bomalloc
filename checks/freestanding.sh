#!/bin/sh
# Link a concrete instantiation. Building a generic library alone cannot
# detect every dependency on a heap or OS introduced by a backing source.
set -eu
cd "$(dirname "$0")/.."
for target in aarch64-unknown-none-softfloat x86_64-unknown-none; do
    out="target/freestanding/$target"
    mkdir -p "$out"
    rustc --edition=2024 -O --target "$target" --crate-type rlib \
        --crate-name bomalloc_core crates/bomalloc-core/src/lib.rs \
        -o "$out/libbomalloc_core.rlib"
    rustc --edition=2024 -O --target "$target" \
        --extern "bomalloc_core=$out/libbomalloc_core.rlib" \
        crates/bomalloc-core/tests/reuse.rs -o "$out/reuse"
done
