@echo off
chcp 65001 >nul
echo 正在新增 Windows 防火牆允許規則 (AuraLink TCP Port 8765)...
netsh advfirewall firewall delete rule name="AuraLink PC-iPhone Bridge" >nul 2>&1
netsh advfirewall firewall add rule name="AuraLink PC-iPhone Bridge" dir=in action=allow protocol=TCP localport=8765 profile=private,domain,public
if %errorlevel%==0 (
    echo.
    echo [成功] 已放行 Port 8765！現在您的 iPhone 在同一個 Wi-Fi 下可以順利連線。
) else (
    echo.
    echo [失敗] 請對此檔案按右鍵，選擇「以系統管理員身分執行」！
)
echo.
pause
