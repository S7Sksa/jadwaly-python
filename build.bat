@echo off
chcp 65001 >nul
title Jadwaly - Auto Build
cd /d "%~dp0"

echo ========================================
echo       Jadwaly EXE Builder
echo ========================================
echo.

if not exist "build.spec" (
    echo ERROR: build.spec not found!
    pause
    exit /b 1
)

echo Building Jadwaly.exe...
echo.

py -m PyInstaller --clean --noconfirm build.spec

if errorlevel 1 (
    echo.
    echo BUILD FAILED!
    pause
    exit /b 1
)

echo.
echo ========================================
echo       BUILD SUCCESSFUL!
echo ========================================
echo.

explorer "%~dp0dist"

pause