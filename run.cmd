@echo off
setlocal

rem Prefer the workspace-local Java 11 and Maven setup when available.
if exist "%~dp0.java-tools\run-original.ps1" goto local_setup

rem Otherwise use Java and Maven from the current environment.
pushd "%~dp0perception" || exit /b 1
call run.cmd
set "run_exit_code=%errorlevel%"
popd
exit /b %run_exit_code%

:local_setup
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0.java-tools\run-original.ps1"
exit /b %errorlevel%
