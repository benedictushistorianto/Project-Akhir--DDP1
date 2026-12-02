@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"

title Whenyhh.ai - Peluncur All-in-One (App + Ollama Hemat VRAM)

echo ============================================================
echo   Whenyhh.ai - Peluncur 1-Klik (Aplikasi + Ollama Lokal)
echo   Alamat web   : http://127.0.0.1:8000
echo   Kelola Ollama, Impor GGUF, Load/Unload, ^& Modifikasi Model
echo   langsung dari menu 'Atur Model' di dalam aplikasi web.
echo   Tekan Ctrl+C di jendela ini untuk menghentikan server web.
echo ============================================================
echo.

:: [1/3] Siapkan lingkungan Python (.venv / uv)
set "USE_VENV_DIRECT=0"
where uv >nul 2>&1
if errorlevel 1 (
    if exist ".venv\Scripts\python.exe" (
        echo [INFO] 'uv' tidak di PATH, memakai .venv lokal langsung...
        set "USE_VENV_DIRECT=1"
    ) else (
        echo [ERROR] 'uv' tidak ditemukan dan .venv belum ada. Jalankan setup.bat sekali terlebih dahulu.
        pause
        exit /b 1
    )
) else (
    if not exist ".venv\Scripts\python.exe" (
        echo [1/3] Virtual environment belum ada. Menjalankan uv sync otomatis...
        uv sync
        if errorlevel 1 (
            echo [ERROR] Gagal menyiapkan lingkungan Python.
            pause
            exit /b 1
        )
    )
)

:: [2/3] Deteksi & nyalakan Ollama lokal otomatis dengan flag hemat VRAM (jika terpasang)
where ollama >nul 2>&1
if not errorlevel 1 (
    powershell -NoProfile -Command "try { Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
    if errorlevel 1 (
        echo [2/3] Menyalakan Ollama lokal di latar belakang ^(Flash Attention + KV q8_0 + ctx 4096^)...
        set "OLLAMA_HOST=127.0.0.1:11434"
        set "OLLAMA_FLASH_ATTENTION=1"
        set "OLLAMA_KV_CACHE_TYPE=q8_0"
        set "OLLAMA_CONTEXT_LENGTH=4096"
        start "Whenyhh Ollama Lokal" /min cmd /c "ollama serve"
        timeout /t 2 /nobreak >nul
    ) else (
        echo [2/3] Ollama lokal sudah aktif di 127.0.0.1:11434.
        echo       ^(Gunakan tombol 'Restart Ollama Hemat VRAM' di menu Atur Model bila perlu menyegarkan flag VRAM.^)
    )
) else (
    echo [2/3] Ollama tidak terdeteksi di PATH ^(tetap bisa memakai LM Studio, Custom GGUF, BYOM, atau Mock Offline^).
)

:: [3/3] Nyalakan server web Whenyhh.ai & buka browser otomatis
echo [3/3] Membuka browser ke http://127.0.0.1:8000 dalam 2 detik...
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8000/?ui=20261202e"

if "%USE_VENV_DIRECT%"=="1" (
    ".venv\Scripts\python.exe" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
) else (
    uv run python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
)

echo.
echo [INFO] Server Whenyhh.ai telah berhenti.
pause
exit /b %ERRORLEVEL%
