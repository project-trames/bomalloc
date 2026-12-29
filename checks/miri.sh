#!/bin/sh
# Use a nightly toolchain with Miri installed. The allocator core never
# reconstructs addresses. The hosted GlobalAlloc boundary does.
set -eu
cd "$(dirname "$0")/.."
MIRIFLAGS="-Zmiri-strict-provenance -Zmiri-preemption-rate=0.05" \
    cargo miri test -p bomalloc-core --locked --test advice --test concurrent \
    --test behavior --test reuse --test batch --test cache --test buffer \
    --test runs --test locality --test growth --test directory
for model in '' '-Zmiri-tree-borrows'; do
    MIRIFLAGS="-Zmiri-preemption-rate=0.05 $model" \
        cargo miri test -p bomalloc --locked --test installed --test hosted --test reborrow
    MIRIFLAGS="-Zmiri-preemption-rate=0.05 $model" \
        cargo miri test -p bomalloc-ffi --locked --test contract --test pages --test isolation
done
