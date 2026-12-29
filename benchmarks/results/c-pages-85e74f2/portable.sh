set -ex
export CARGO_NET_OFFLINE=true RUSTUP_TOOLCHAIN=nightly-2026-10-16
cargo test --release --locked -p bomalloc-ffi -p bomalloc --tests
BO_STRESS_BATCHES=32768 cargo test --release -p bomalloc-ffi --locked --test traffic
sh checks/abi.sh
python3 -B checks/dynamic.py target/release/libbomalloc_ffi.so
cc -std=c11 -O3 -pthread -Iinclude -DCAPACITY=1 -DUNIFIED=1 benchmarks/experiments/prefixless-a7e8a96/stress.c target/release/libbomalloc_ffi.a -ldl -lm -o stress
./stress
echo FINISH
