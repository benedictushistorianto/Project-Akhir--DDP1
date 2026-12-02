@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

title Whenyhh.ai - Server Ollama Lokal (Optimal VRAM)

echo ============================================================
echo   Whenyhh.ai - Peluncur Ollama Lokal (127.0.0.1:11434)
echo   Flash Attention + KV Cache q8_0 aktif untuk hemat VRAM
echo ============================================================
echo.

where ollama >nul 2>&1
if errorlevel 1 (
    echo [ERROR] 'ollama' belum terpasang atau belum masuk PATH Windows.
    echo         Pasang Ollama dari https://ollama.com/download terlebih dahulu.
    pause
    exit /b 1
)

echo Pilih kapasitas konteks Ollama:
echo   [1] 4096  (Default aman GPU 8GB VRAM + rekaman layar OBS)
echo   [2] 8192  (GPU 12GB VRAM / Mode Bebas Model Lokal menengah)
echo   [3] 16384 (GPU 16GB+ VRAM / Mode Bebas Model Lokal panjang)
echo.
set "CTX_CHOICE=1"
set /p CTX_CHOICE="Pilih nomor [1-3, Enter=1]: "

set "OLLAMA_CONTEXT_LENGTH=4096"
if "%CTX_CHOICE%"=="2" set "OLLAMA_CONTEXT_LENGTH=8192"
if "%CTX_CHOICE%"=="3" set "OLLAMA_CONTEXT_LENGTH=16384"

set "OLLAMA_HOST=127.0.0.1:11434"
set "OLLAMA_FLASH_ATTENTION=1"
set "OLLAMA_KV_CACHE_TYPE=q8_0"

echo.
echo [INFO] OLLAMA_HOST=%OLLAMA_HOST%
echo [INFO] OLLAMA_FLASH_ATTENTION=%OLLAMA_FLASH_ATTENTION%
echo [INFO] OLLAMA_KV_CACHE_TYPE=%OLLAMA_KV_CACHE_TYPE%
echo [INFO] OLLAMA_CONTEXT_LENGTH=%OLLAMA_CONTEXT_LENGTH%
echo.
echo [INFO] Menyalakan layanan ollama serve... (Biarkan jendela ini tetap terbuka)
echo.
ollama serve
pause
exit /b %ERRORLEVEL%
