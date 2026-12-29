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
cargo build-ffi --locked || exit /b 1
copy /y target\x86_64-pc-windows-gnu\release\bomalloc_ffi.dll bin\old\
gcc -O3 -std=c11 -Iinclude client.c target/x86_64-pc-windows-gnu/release/libbomalloc_ffi.dll.a -o bin/old/client.exe
