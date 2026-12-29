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
if "%1"=="run" (
 python matrix.py windows
 exit /b
)
if not exist ferroc-win (
 python benchmarks\results\6ea2fe3\windows\prepare.py || exit /b 1
 python benchmarks\results\6ea2fe3\windows\link.py || exit /b 1
 python benchmarks\experiments\tail-c\followup\windows\adapt.py benchmarks\experiments\tail-c\probes checks || exit /b 1
)
gcc -v
cargo build --release --manifest-path benchmarks/rust-peers/Cargo.toml --bins || exit /b 1
cargo build --release --locked --manifest-path benchmarks/Cargo.toml --features extended --bins || exit /b 1
if "%1"=="base" (
 if not exist bin\old mkdir bin\old
 copy /y benchmarks\target\x86_64-pc-windows-gnu\release\bomalloc-compare.exe bin\old\
 copy /y benchmarks\target\x86_64-pc-windows-gnu\release\c-api.exe bin\old\
 exit /b
)
python winextra.py
