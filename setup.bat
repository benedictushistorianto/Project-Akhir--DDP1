@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"

title Whenyhh.ai - Inisiasi Lingkungan (uv sync)

echo ============================================================
echo   Whenyhh.ai - Setup ^& Inisiasi Lingkungan Python (uv)
echo   Folder: %CD%
echo ============================================================
echo.

where uv >nul 2>&1
if errorlevel 1 (
    echo [INFO] 'uv' belum terpasang di sistem ini.
    set /p INSTALL_UV="Pasang 'uv' otomatis sekarang? [Y/N]: "
    if /i "%INSTALL_UV%"=="Y" (
        echo [INFO] Mengunduh dan memasang uv via PowerShell...
        powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
        set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"
        where uv >nul 2>&1
        if errorlevel 1 (
            echo [ERROR] Instalasi uv selesai namun belum terdeteksi di PATH. Tutup jendela ini lalu jalankan setup.bat lagi.
            pause
            exit /b 1
        )
    ) else (
        echo [BATAL] Silakan pasang uv terlebih dahulu dari https://docs.astral.sh/uv/
        pause
        exit /b 1
    )
)

echo [1/3] Versi uv terdeteksi:
uv --version
echo.

echo [2/3] Menyelaraskan dependensi Python (.venv) dengan uv sync...
uv sync
if errorlevel 1 (
    echo [ERROR] uv sync gagal. Pastikan koneksi internet aktif pada inisiasi pertama.
    pause
    exit /b 1
)
echo.

echo [3/3] Memeriksa kelengkapan aset vendor lokal...
if not exist "static\vendor\cytoscape.min.js" (
    set /p FETCH_V="Unduh aset visualisasi offline (Cytoscape & Plotly) sekarang? [Y/N]: "
    if /i "%FETCH_V%"=="Y" (
        uv run python scripts/fetch_vendor.py
    ) else (
        echo [INFO] Dilewati. Aplikasi tetap berjalan offline penuh dengan renderer SVG bawaan.
    )
) else (
    echo [OK] Aset vendor offline sudah tersedia.
)

echo.
echo ============================================================
echo   Inisiasi SELESAI!
echo   - Klik ganda main_program.bat untuk menjalankan aplikasi
echo   - Klik ganda testing.bat untuk menjalankan seluruh unit test
echo   - Klik ganda start_ollama_8gb.bat untuk menyalakan Ollama lokal
echo ============================================================
pause
exit /b 0
