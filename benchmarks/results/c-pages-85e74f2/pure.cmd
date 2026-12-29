@echo off
set PATH=%CD%\mingw64\bin;%USERPROFILE%\radioconda;%PATH%;C:\msys64\usr\bin
set PYTHONUTF8=1
set CC=gcc
set CXX=g++
set CXXFLAGS=-mcx16
set CARGO_NET_OFFLINE=true
set CARGO_BUILD_JOBS=6
set RUSTUP_TOOLCHAIN=nightly-2026-10-16-x86_64-pc-windows-gnu
set CARGO_BUILD_TARGET=x86_64-pc-windows-gnu
set BOMALLOC_PEERS=%CD%\peers
mkdir pure || exit /b 1
python -c "from pathlib import Path; import shutil; src=Path('benchmarks/rust-peers'); d=Path('pure')/src; d.mkdir(parents=True); shutil.copytree('benchmarks/src','pure/benchmarks/src'); shutil.copytree(src/'src',d/'src'); shutil.copy(src/'Cargo.lock',d); (d/'Cargo.toml').write_text((src/'Cargo.toml').read_text().replace('../../ferroc-win','../../../ferroc-win'))" || exit /b 1
for %%R in (85e74f2 6855d41) do (
 tar -mxf %%R.tgz -C pure || exit /b 1
 cargo tree --locked --manifest-path pure/benchmarks/rust-peers/Cargo.toml --edges features > pure/%%R.txt || exit /b 1
 cargo build --release --locked --manifest-path pure/benchmarks/rust-peers/Cargo.toml --bin rust-peers || exit /b 1
 copy /y pure\benchmarks\rust-peers\target\x86_64-pc-windows-gnu\release\rust-peers.exe pure\%%R.exe || exit /b 1
)
python -B rust_only.py pure || exit /b 1
echo FINISH
