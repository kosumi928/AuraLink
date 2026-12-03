@echo off
chcp 65001 >nul
cd /d "%~dp0"
title AuraLink — PC ↔ iPhone 監控與傳輸中心

echo ========================================================
echo   AuraLink — Windows 電腦 ↔ iPhone 監控與傳檔伺服器
echo ========================================================
echo.

if not exist ".venv\Scripts\python.exe" (
    echo [1/2] 首次啟動：正在建立 Python 虛擬環境並安裝必要套件...
    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
)

echo [啟動中] 正在啟動伺服器並自動開啟電腦端配對 QR Code 控制台...
start "" cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:8765/host"

.\.venv\Scripts\python.exe -m uvicorn server.main:app --host 0.0.0.0 --port 8765
pause
