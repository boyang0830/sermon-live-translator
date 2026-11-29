@echo off
title Sermon Live Translator
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
if errorlevel 1 (
    echo.
    echo Server exited with an error. Press any key to close...
    pause >nul
)
