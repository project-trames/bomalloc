set -ex
export BOMALLOC_PEERS="$PWD/peers" CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=6
mkdir -p bin/old bin/abort bin/unwind
b=benchmarks/target/release
cp "$b"/app-?? "$b"/app-sys "$b"/bomalloc-compare "$b"/c-api benchmarks/rust-peers/target/release/{rust-peers,app-talc,app-ferroc} bin/
cargo build --manifest-path benchmarks/Cargo.toml --locked --features lab --release --bin address-span
cp "$b"/address-span bin/
for a in unwind abort; do
 if [ "$a" = abort ]; then cargo build-ffi --locked; else cargo build -p bomalloc-ffi --release --locked; fi
 d=bin/$a
 if [ "$(uname)" = Darwin ]; then
 cp target/release/libbomalloc_ffi.dylib "$d/"
 install_name_tool -id @loader_path/libbomalloc_ffi.dylib "$d/libbomalloc_ffi.dylib"
 codesign -fs - "$d/libbomalloc_ffi.dylib"
 else cp target/release/libbomalloc_ffi.so "$d/"; fi
 cc -O3 -std=c11 -Iinclude benchmarks/experiments/tail-c/probes/client.c -L"$d" -lbomalloc_ffi -Wl,-rpath,'$ORIGIN' -o "$d/client"
done
s=crates/bomalloc-core/src
cp "$s/segment.rs" new-seg; cp "$s/arena.rs" new-arena
trap 'cp new-seg "$s/segment.rs"; cp new-arena "$s/arena.rs"' EXIT
cp old.rs "$s/segment.rs"; cp old-arena.rs "$s/arena.rs"
cargo build --manifest-path benchmarks/Cargo.toml --locked --features extended --release --bin bomalloc-compare --bin c-api
cp "$b"/bomalloc-compare "$b"/c-api bin/old/
rustc -Vv >bin/compiler
