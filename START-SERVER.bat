@echo off
chcp 65001 >nul
title AI Marketing OS - Server
cd /d "%~dp0"
echo.
echo   Starting AI Marketing OS server... (close this window to stop)
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\serve.ps1" %*
echo.
echo   Server stopped. Press any key to close.
pause >nul
