@echo off
set PYTHONUTF8=1
set PATH=%USERPROFILE%\radioconda;%PATH%
set RUSTUP_TOOLCHAIN=nightly-2026-10-16
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" || exit /b 1
python diag.py || exit /b 1
python probe.py windows
