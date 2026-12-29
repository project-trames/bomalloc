@echo off
set PYTHONUTF8=1
set PATH=%USERPROFILE%\radioconda;%PATH%
call "C:\Program Files\Microsoft Visual Studio\2022\Community\VC\Auxiliary\Build\vcvars64.bat" || exit /b 1
python -B compile_scope.py %*
