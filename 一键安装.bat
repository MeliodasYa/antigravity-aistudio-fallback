@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ======================================================
echo   AI Studio Fallback - 一键安装（自动适配本机路径）
echo ======================================================
echo.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1"
echo.
pause
