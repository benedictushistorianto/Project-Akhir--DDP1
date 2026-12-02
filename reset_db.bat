@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

title Whenyhh.ai - Reset Basis Data Lokal (Seed Ulang)

echo ============================================================
echo   Whenyhh.ai - Reset Basis Data SQLite Lokal (whenyhh.db)
echo ============================================================
echo.
echo PERINGATAN: Tindakan ini akan menghapus seluruh skenario kustom,
echo             cabang, dan riwayat lokal lalu mengembalikan 3 skenario
echo             bawaan saat main_program.bat dijalankan berikutnya.
echo             Pastikan server Whenyhh.ai sudah dimatikan sebelum lanjut.
echo.
set /p CONFIRM="Ketik RESET untuk melanjutkan (atau Enter untuk batal): "
if /i not "%CONFIRM%"=="RESET" (
    echo [BATAL] Basis data tidak diubah.
    pause
    exit /b 0
)

if exist "whenyhh.db" del /f /q "whenyhh.db"
if exist "whenyhh.db-wal" del /f /q "whenyhh.db-wal"
if exist "whenyhh.db-shm" del /f /q "whenyhh.db-shm"

echo.
echo [OK] Berkas whenyhh.db telah dibersihkan. Jalankan main_program.bat untuk inisiasi seed baru.
pause
exit /b 0
