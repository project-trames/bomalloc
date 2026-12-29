set -ex
export BOMALLOC_PEERS="$PWD/peers" CARGO_NET_OFFLINE=true CARGO_BUILD_JOBS=6
cargo build --manifest-path benchmarks/Cargo.toml --locked --features extended --release --bins
cargo build --manifest-path benchmarks/rust-peers/Cargo.toml --locked --release --bins
