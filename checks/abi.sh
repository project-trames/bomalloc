#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
cargo build-ffi --locked
dir="${CARGO_TARGET_DIR:-$PWD/target}/release"
cc -std=c11 -Wall -Werror -pthread -Iinclude checks/abi.c -L"$dir" \
    -lbomalloc_ffi -Wl,-rpath,"$dir" -o "$dir/abi-test"
"$dir/abi-test"

cc -std=c11 -Wall -Werror -pthread -Iinclude checks/abi.c \
    "$dir/libbomalloc_ffi.a" -ldl -lm -o "$dir/abi-test-static"
"$dir/abi-test-static"
