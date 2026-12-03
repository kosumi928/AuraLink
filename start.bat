@echo off
chcp 65001 >nul
cd /d "%~dp0"
title AuraLink — 啟動背景系統匣

if not exist ".venv\Scripts\python.exe" (
    echo [首次啟動] 正在建立 Python 虛擬環境並安裝必要套件...
    python -m venv .venv
    .\.venv\Scripts\python.exe -m pip install -r requirements.txt
)

if exist ".venv\Scripts\pythonw.exe" (
    echo [啟動成功] AuraLink 已在背景系統匣啟動，正在開啟配對控制台...
    start "" ".\.venv\Scripts\pythonw.exe" "tray_app.py"
    timeout /t 1 /nobreak >nul
    exit /b 0
)

.\.venv\Scripts\python.exe -m uvicorn server.main:app --host 0.0.0.0 --port 8765
pause
