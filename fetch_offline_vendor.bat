@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"

title Whenyhh.ai - Unduh Aset Offline (Vendor JS)

echo ============================================================
echo   Whenyhh.ai - Pengunduh Pustaka Frontend Offline
echo   Mengunduh Cytoscape, Dagre, Plotly, Marked, dan DOMPurify
echo ============================================================
echo.

where uv >nul 2>&1
if errorlevel 1 (
    echo [ERROR] 'uv' tidak ditemukan. Jalankan setup.bat terlebih dahulu.
    pause
    exit /b 1
)

uv run python scripts/fetch_vendor.py
if errorlevel 1 (
    echo [ERROR] Gagal mengunduh sebagian/seluruh aset vendor. Periksa koneksi internet.
    pause
    exit /b 1
)

echo.
echo [OK] Seluruh aset offline tersimpan di static\vendor\.
pause
exit /b 0
