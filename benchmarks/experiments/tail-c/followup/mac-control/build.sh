#!/bin/sh
# Use a fresh scratch directory and the repository root as the first argument.
set -eu
repo=$1
src=$(cd "$(dirname "$0")" && pwd)
mkdir work bin
git -C "$repo" archive 4dacc1e Cargo.toml Cargo.lock crates include benchmarks/src \
    benchmarks/Cargo.toml benchmarks/Cargo.lock benchmarks/build.rs \
    benchmarks/experiments/tail-c/probes/once.diff | tar xf - -C work
cd work
for mode in base once; do
    if [ "$mode" = once ]; then
        git apply --unidiff-zero benchmarks/experiments/tail-c/probes/once.diff
    fi
    cargo build --locked --release -p bomalloc-ffi
    cargo build --locked --release --manifest-path benchmarks/Cargo.toml --bin c-api
    cp target/release/libbomalloc_ffi.dylib "../bin/$mode.dylib"
    cp benchmarks/target/release/c-api "../bin/$mode"
    if [ "$mode" = base ]; then
        cp "$src/sql-control.rs.in" benchmarks/src/bin/sql-control.rs
        cargo build --locked --manifest-path benchmarks/Cargo.toml --release --bin sql-control
        cp benchmarks/target/release/sql-control ../bin
    fi
done
cd ..
for mode in base once; do
    mkdir "bin/$mode-lib"
    cp "bin/$mode.dylib" "bin/$mode-lib/libbomalloc_ffi.dylib"
done
for driver in client burst; do
    cc -O3 -std=c11 -Wall -Werror -pthread -Iwork/include \
        "$repo/benchmarks/experiments/tail-c/probes/$driver.c" \
        -Lbin/base-lib -lbomalloc_ffi -Wl,-headerpad_max_install_names -o "bin/base-lib/$driver"
    name=$(otool -D bin/base.dylib | tail -1)
    install_name_tool -change "$name" @loader_path/libbomalloc_ffi.dylib "bin/base-lib/$driver"
    codesign --force -s - "bin/base-lib/$driver"
    cp "bin/base-lib/$driver" "bin/once-lib/$driver"
    otool -L "bin/once-lib/$driver" | grep @loader_path
done
