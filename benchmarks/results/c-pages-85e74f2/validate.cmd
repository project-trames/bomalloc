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
set BO_STRESS_BATCHES=32768
cargo test --release --locked -p bomalloc-ffi -p bomalloc --tests || exit /b 1
python -B benchmarks\experiments\tail-c\followup\windows\adapt.py benchmarks\experiments\tail-c\probes checks || exit /b 1
set INC=-Iinclude -Ibenchmarks/experiments/tail-c/followup/windows
set IMP=target/x86_64-pc-windows-gnu/release/libbomalloc_ffi.dll.a
set PATH=%CD%\bin\abort;%PATH%
gcc -std=c11 -Wall -Werror -O3 %INC% abi.c %IMP% -o abi-test.exe || exit /b 1
abi-test.exe || exit /b 1
gcc -std=c11 -O3 %INC% -DCAPACITY=1 -DUNIFIED=1 benchmarks/experiments/prefixless-a7e8a96/stress.c %IMP% -o stress.exe || exit /b 1
stress.exe || exit /b 1
python -B checks/dynamic.py bin\abort\bomalloc_ffi.dll || exit /b 1
echo FINISH
