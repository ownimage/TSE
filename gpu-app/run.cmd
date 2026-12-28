@echo off
setlocal
pushd "%~dp0" || exit /b 1
if not exist ".venv\Scripts\python.exe" (
    echo Create the virtual environment and install requirements first; see README.md.
    popd
    exit /b 1
)
".venv\Scripts\python.exe" -m tse_gpu %*
set "run_exit_code=%errorlevel%"
popd
exit /b %run_exit_code%
