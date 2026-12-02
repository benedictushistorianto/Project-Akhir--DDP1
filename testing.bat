@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"

title Whenyhh.ai - Pengujian Otomatis (pytest)

echo ============================================================
echo   Whenyhh.ai - Suite Pengujian Otomatis (Bebas GPU / Offline)
echo ============================================================
echo.

where uv >nul 2>&1
if errorlevel 1 (
    if exist ".venv\Scripts\python.exe" (
        echo [INFO] 'uv' tidak di PATH, memakai .venv lokal langsung...
        ".venv\Scripts\python.exe" -m pytest -v %*
        set "EXIT_CODE=%ERRORLEVEL%"
        goto :done
    )
    echo [ERROR] 'uv' tidak ditemukan dan .venv belum tersedia. Jalankan setup.bat terlebih dahulu.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [INFO] Menyiapkan virtual environment via uv sync...
    uv sync
    if errorlevel 1 (
        echo [ERROR] Gagal menjalankan uv sync.
        pause
        exit /b 1
    )
)

echo Pilih cakupan pengujian:
echo   [1] Jalankan SEMUA suite uji (disarankan sebelum commit/demo)
echo   [2] Uji cepat LLM Resilience ^& Mode Bebas Lokal
echo   [3] Uji cepat Audit UI Anti-AI-Slop ^& Offline
echo   [4] Uji cepat Kontrak API ^& Worldbuilder/OOC
echo.
set "CHOICE=1"
if not "%~1"=="" (
    echo [INFO] Menjalankan argumen kustom: pytest -v %*
    ".venv\Scripts\python.exe" -m pytest -v %*
    set "EXIT_CODE=%ERRORLEVEL%"
    goto :done
)
set /p CHOICE="Pilih nomor [1-4, Enter=1]: "

if "%CHOICE%"=="2" (
    ".venv\Scripts\python.exe" -m pytest tests/test_llm_resilience.py tests/test_context_compiler_o1.py -v
) else if "%CHOICE%"=="3" (
    ".venv\Scripts\python.exe" -m pytest tests/test_ui_static_audit.py -v
) else if "%CHOICE%"=="4" (
    ".venv\Scripts\python.exe" -m pytest tests/test_api_contracts.py tests/test_worldbuilder_and_ooc.py -v
) else (
    ".venv\Scripts\python.exe" -m pytest -v
)
set "EXIT_CODE=%ERRORLEVEL%"

:done
echo.
if "%EXIT_CODE%"=="0" (
    echo [LULUS] Seluruh pengujian berhasil tanpa galat.
) else (
    echo [GAGAL] Terdapat pengujian gagal ^(kode keluar %EXIT_CODE%^). Periksa ringkasan di atas.
)
echo.
pause
exit /b %EXIT_CODE%
