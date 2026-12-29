set -eu
cargo build-ffi --offline --locked
d=bin/old
if [ "$(uname)" = Darwin ];then
cp target/release/libbomalloc_ffi.dylib "$d/"
install_name_tool -id @loader_path/libbomalloc_ffi.dylib "$d/libbomalloc_ffi.dylib"
codesign -fs - "$d/libbomalloc_ffi.dylib"
else
cp target/release/libbomalloc_ffi.so "$d/"
fi
cc -O3 -std=c11 -Iinclude benchmarks/experiments/tail-c/probes/client.c -L"$d" -lbomalloc_ffi -Wl,-rpath,'$ORIGIN' -o "$d/client"
