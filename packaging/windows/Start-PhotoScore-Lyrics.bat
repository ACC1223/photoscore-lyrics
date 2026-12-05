@echo off
setlocal EnableExtensions DisableDelayedExpansion
if "%~1"=="" (
    powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0Start-PhotoScore-Lyrics.ps1"
) else (
    powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%~dp0Start-PhotoScore-Lyrics.ps1" -Score "%~1"
)
set "status=%errorlevel%"
if not "%status%"=="0" pause
exit /b %status%
