@echo off
chcp 65001 >nul
echo 正在為有線網路卡啟用 Wake-on-LAN (Magic Packet 網路喚醒)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-NetAdapter -Physical | Where-Object {$_.Status -eq 'Up'} | ForEach-Object { Write-Host ('設定網卡: ' + $_.Name); Enable-NetAdapterPowerManagement -Name $_.Name -WakeOnMagicPacket -ErrorAction SilentlyContinue; Set-NetAdapterAdvancedProperty -Name $_.Name -RegistryKeyword '*WakeOnMagicPacket' -RegistryValue 1 -ErrorAction SilentlyContinue }"
echo.
echo [完成] 已嘗試在 Windows 端啟用 Wake-on-LAN。
echo 注意：請確認電腦 BIOS 設定中的「Wake on LAN / Power On By PCI-E」也已設為 Enabled。
echo.
pause
