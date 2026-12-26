#!/bin/sh
set -eu
top=$PWD
arch=$1
if test "$arch" = pve; then
    triple=x86_64-unknown-linux-gnu
    export CARGO_TARGET_X86_64_UNKNOWN_LINUX_GNU_LINKER="$top/clang-linux" CC_x86_64_unknown_linux_gnu="$top/clang-linux" AR_x86_64_unknown_linux_gnu="$top/ld/llvm-ar"
elif test "$arch" = linux; then
    triple=aarch64-unknown-linux-gnu
else
    triple=aarch64-apple-darwin
fi
export CARGO_BUILD_JOBS=4
mkdir -p "$arch/bin"
if ! test -d "$arch/src"; then cp -R bundle/base "$arch/src"; fi
cd "$arch/src"
run_cargo() {
    cargo build --release --offline --locked --target "$triple" "$@"
}
if [ "$#" -eq 1 ]; then
    set -- "$arch" base once lend cap tiny
fi
shift
for v in "$@"; do
    echo "Building $v"
    for f in bomalloc-core/src/segment.rs bomalloc/src/lib.rs bomalloc-ffi/src/lib.rs; do
        if ! cmp -s "$top/bundle/$v/crates/$f" "crates/$f"; then cp "$top/bundle/$v/crates/$f" "crates/$f"; fi
    done
    dest="../bin/$v"
    mkdir -p "$dest"
    if test "$v" = base || test "$v" = once; then
        run_cargo -p bomalloc-ffi
        lib=target/$triple/release
        if test "$arch" != mac; then
            compiler=cc
            if test "$arch" = pve; then compiler="$top/clang-linux"; fi
            cp "$lib/libbomalloc_ffi.so" "$dest/"
            for program in client burst; do
                "$compiler" -Wall -Werror -std=c11 -O3 -pthread -Iinclude "$program.c" -L"$lib" -lbomalloc_ffi -Wl,-rpath,'$ORIGIN' -o "$dest/$program"
            done
        else
            cp "$lib/libbomalloc_ffi.dylib" "$dest/"
            install_name_tool -id @loader_path/libbomalloc_ffi.dylib "$dest/libbomalloc_ffi.dylib"
            codesign -fs - "$dest/libbomalloc_ffi.dylib"
            for program in client burst; do
                cc -Wall -Werror -std=c11 -O3 -pthread -Iinclude "$program.c" -L"$dest" -lbomalloc_ffi -o "$dest/$program"
            done
        fi
    fi
    if test "$v" = once; then
        run_cargo --manifest-path benchmarks/Cargo.toml --bin c-api
    else
        run_cargo --manifest-path benchmarks/Cargo.toml --bins
        cp benchmarks/target/$triple/release/bomalloc-compare benchmarks/target/$triple/release/retention "$dest/"
    fi
    cp benchmarks/target/$triple/release/c-api "$dest/"
done
