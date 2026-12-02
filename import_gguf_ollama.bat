@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

title Whenyhh.ai - Impor Model GGUF Lokal ke Ollama

echo ============================================================
echo   Whenyhh.ai - Impor File .gguf Lokal ke Ollama
echo   Pilih file .gguf dari disk ^(mis. D:\AI models\models\...^)
echo   untuk didaftarkan menjadi model Ollama siap pakai.
echo ============================================================
echo.

where ollama >nul 2>&1
if errorlevel 1 (
    echo [ERROR] 'ollama' belum terpasang atau belum masuk PATH Windows.
    echo         Pasang Ollama dari https://ollama.com/download terlebih dahulu.
    pause
    exit /b 1
)

:: Pastikan layanan ollama serve aktif di 127.0.0.1:11434
powershell -NoProfile -Command "try { Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/tags' -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if errorlevel 1 (
    echo [INFO] Layanan Ollama belum menyala. Menyalakan sementara di latar belakang...
    set "OLLAMA_HOST=127.0.0.1:11434"
    set "OLLAMA_FLASH_ATTENTION=1"
    set "OLLAMA_KV_CACHE_TYPE=q8_0"
    start "Ollama Serve" /min cmd /c "ollama serve"
    timeout /t 3 /nobreak >nul
)

echo [1/3] Membuka jendela pilih file .gguf...
set "INIT_DIR=D:\AI models\models"
if not exist "%INIT_DIR%" set "INIT_DIR=%USERPROFILE%"

set "GGUF_PATH="
for /f "usebackq delims=" %%F in (`powershell -NoProfile -STA -Command "Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.OpenFileDialog; $d.InitialDirectory = '%INIT_DIR%'; $d.Filter = 'Model GGUF (*.gguf)|*.gguf|Semua File (*.*)|*.*'; $d.Title = 'Pilih File Model .gguf Lokal'; if ($d.ShowDialog() -eq 'OK') { Write-Output $d.FileName }"`) do (
    set "GGUF_PATH=%%F"
)

if "%GGUF_PATH%"=="" (
    echo.
    set /p GGUF_PATH="Dialog ditutup. Tempel path lengkap file .gguf (atau Enter untuk batal): "
)

set "GGUF_PATH=%GGUF_PATH:"=%"
if "%GGUF_PATH%"=="" (
    echo [BATAL] Tidak ada file .gguf yang dipilih.
    pause
    exit /b 0
)

if not exist "%GGUF_PATH%" (
    echo [ERROR] File tidak ditemukan: "%GGUF_PATH%"
    pause
    exit /b 1
)

:: Buat saran nama model otomatis yang valid untuk Ollama (huruf kecil, tanpa spasi)
for /f "usebackq delims=" %%N in (`powershell -NoProfile -Command "$name = [System.IO.Path]::GetFileNameWithoutExtension('%GGUF_PATH%').ToLower() -replace '[^a-z0-9._-]+','-' -replace '^-+|-+$',''; if (-not $name) { $name = 'local-gguf' }; Write-Output $name"`) do (
    set "SUGGEST_NAME=%%N"
)

echo.
echo File terpilih: "%GGUF_PATH%"
echo.
set "MODEL_ALIAS=%SUGGEST_NAME%"
set /p MODEL_ALIAS="[2/3] Nama model di Ollama [Enter = %SUGGEST_NAME%]: "
if "%MODEL_ALIAS%"=="" set "MODEL_ALIAS=%SUGGEST_NAME%"

echo.
echo [3/3] Mendaftarkan '%MODEL_ALIAS%' ke Ollama (tunggu sebentar)...
set "TMP_MODELFILE=%TEMP%\whenyhh_modelfile_%RANDOM%.txt"
powershell -NoProfile -Command "$p = '%GGUF_PATH%'; [System.IO.File]::WriteAllText('%TMP_MODELFILE%', ('FROM ' + [char]34 + $p + [char]34 + [Environment]::NewLine), [System.Text.UTF8Encoding]::new($false))"

ollama create "%MODEL_ALIAS%" -f "%TMP_MODELFILE%"
set "CREATE_ERR=%ERRORLEVEL%"
if exist "%TMP_MODELFILE%" del /f /q "%TMP_MODELFILE%"

if not "%CREATE_ERR%"=="0" (
    echo.
    echo [ERROR] Gagal mendaftarkan model ke Ollama (kode %CREATE_ERR%).
    echo         Pastikan disk tempat penyimpanan Ollama memiliki ruang kosong cukup.
    pause
    exit /b %CREATE_ERR%
)

echo.
echo ============================================================
echo   [BERHASIL] Model '%MODEL_ALIAS%' siap dipakai!
echo.
echo   Langkah selanjutnya di Whenyhh.ai:
echo   1. Jalankan start_ollama_8gb.bat (jika belum menyala)
echo   2. Jalankan main_program.bat
echo   3. Klik 'Atur Model' -^> pilih Ollama -^> klik 'Pindai Model'
echo      atau ketik nama model: %MODEL_ALIAS%
echo ============================================================
echo.
ollama list
echo.
pause
exit /b 0
