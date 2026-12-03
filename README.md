# AuraLink — Windows PC ↔ iPhone 即時監控、遠端控制與高速傳檔中心

> 一套專為 **Windows 電腦與 iPhone** 打造的開源本機自託管工具。採用 **iOS 18 Liquid Glass 設計風格** 與 **PWA 無限更新架構** —— 無需 Apple 開發者年費、無 7 天側載過期限制，掃描 QR Code 即可連線使用！

![Version](https://img.shields.io/badge/version-1.5.0-0a84ff?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20%E2%86%94%20iPhone%20iOS-30d158?style=flat-square)
![Python](https://img.shields.io/badge/Python-3.10%2B-5e5ce6?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-gray?style=flat-square)

---

## ✨ 核心特色

### 📊 1. 即時硬體效能監控（Apple 圓環儀表）
- WebSocket 每 1.5 秒即時推播：**CPU 使用率與時脈**、**記憶體 RAM**、**NVIDIA GPU（使用率 / VRAM / 溫度）**、**即時上傳下載網速**、**磁碟空間與讀寫速度**、**電池狀態** 與 **開機時長**。
- 動態效能曲線圖 + 執行中程式高耗資源排行（可依記憶體 / CPU 排序）。

### ⏱️ 2. 電腦螢幕使用時間統計
- 背景自動追蹤 Windows 活躍視窗與各應用程式使用時長（超過 3 分鐘無操作自動歸類為閒置），內建 SQLite 紀錄與 **近 7 日趨勢圖**。

### 📁 3. 雙向檔案 / 照片 / 4K 影片高速互傳
- **iPhone → 電腦**：支援從 iPhone 相簿與「檔案」App 多檔上傳，大檔案自動啟用 **8MB 分塊續傳**（突破 Cloudflare 單檔 100MB 限制），即時顯示進度與速度。
- **電腦 → iPhone**：瀏覽電腦常用資料夾與所有磁碟、圖片自動產生縮圖、影片直接串流播放（支援 HTTP Range 拖曳）、支援 iOS 原生 **「存到相簿 / 分享」**。
- **共享剪貼簿**：電腦與 iPhone 一鍵雙向同步文字與連結。

### 🖥️ 4. 即時電腦螢幕預覽與遠端遙控
- 支援多螢幕切換與 3 種畫質模式（省流量 / 標準 / 高解析度），可手動擷取或開啟每 2 秒自動刷新。
- iOS 控制中心風格遙控面板：媒體播放（上一首 / 播放暫停 / 下一首）、系統音量控制（使用 Windows `SendInput` 擴充鍵碼）、以及含防誤觸二次確認的 **遠端待機（熄螢幕保連線隨時可喚醒重啟） / 喚醒螢幕 / 鎖定螢幕 / 關閉螢幕 / 深度睡眠 / 電腦關機（10 秒倒數可取消） / 重新開機**。
- **無黑框背景常駐系統匣 + 開機自動連線**：支援一鍵設定開機自動啟動，開機與休眠喚醒自動重連 Cloudflare 加密通道，並支援 **ntfy.sh / Discord Webhook** 自動推播最新網址到 iPhone，內建 **Wake-on-LAN** MAC 位址查詢與 `enable_wol.bat`。

### 🎨 5. 原生 iOS 18 質感與互動小回饋
- 支援 **深色 OLED / 清爽淺色模式** 一鍵切換、SF Symbols 風格精細圖示、懸浮毛玻璃底部導覽列。
- 內建 **靈動島（Dynamic Island）動態通知膠囊**、控制中心 HUD 彈窗、PIN 碼錯誤震動、點擊光暈波紋與可開關的 **輕柔 Taptic 微音效回饋**。

### 🔐 6. 安全連線與無限更新架構
- **4–6 位數 PIN 碼驗證**（支援錯誤次數防暴力破解 + 記住裝置 30 天）。
- 支援 **區網 Wi-Fi 掃碼直連**，並內建一鍵啟動 **Cloudflare Quick Tunnel（免費加密 HTTPS）**，外出使用 4G/5G 也能安全存取。
- 加入 iPhone 主畫面（PWA）即享有原生全螢幕體驗，電腦端更新後可無限次即時同步至 iPhone。

---

## 🚀 快速開始（兩種方式，免裝 Python 也能用！）

### 方式一：直接下載獨立執行檔（最推薦 ⭐）
1. 前往 [Releases 最新發佈頁](https://github.com/kosumi928/AuraLink/releases/latest) 下載 **`AuraLink.exe`**。
2. 直接雙擊執行 **`AuraLink.exe`** —— 它會常駐在 Windows 右下角系統匣（無黑框視窗），自動開啟配對控制台與加密遠端連線！
3. 右鍵點系統匣的 **AuraLink 圖示** 勾選「開機自動背景啟動」，之後開機就會自動啟動並連線！

### 方式二：從原始碼執行（開發者／自訂修改）
- 需要 **Windows 10 / 11** 與 **Python 3.10+**（安裝時勾選 `Add Python to PATH`）：
1. **下載此專案**（點擊右上角 `Code` → `Download ZIP` 解壓縮，或執行 `git clone`）：
   ```bash
   git clone https://github.com/kosumi928/AuraLink.git
   cd AuraLink
   ```
2. **雙擊執行 `start.bat`**：
   - 首次執行會自動建立 `.venv` 並安裝必要套件，完成後自動開啟 **電腦端配對控制台**（`http://127.0.0.1:8765/host`）。
3. **用 iPhone 掃描 QR Code 連線**：
   - **外出或免設定防火牆推薦**：在電腦配對控制台點擊 **「一鍵開啟外出遠端連線」**（首次會自動下載官方 `cloudflared`），用 iPhone 相機掃描 QR Code 並輸入畫面上顯示的 **4 位數 PIN 碼**。
   - **純區網 Wi-Fi 直連**：先對 `allow_firewall.bat` 按右鍵 →「以系統管理員身分執行」放行 Port `8765`，再掃描區網 QR Code。
   - 在 iPhone Safari 點擊底部 **「分享」→「加入主畫面」**，即可像原生 App 一樣使用！

---

## 🛡️ 隱私與安全說明
- 所有檔案傳輸、監控數據與使用紀錄皆 **100% 儲存在您自己的 Windows 電腦上**（`data/` 目錄已預設加入 `.gitignore`，不會上傳至任何第三方伺服器）。
- 電腦端配對控制台（`/host`）強制限制僅限本機（`127.0.0.1`）存取，外部連線皆須通過 PIN 碼驗證。

## 📄 授權條款
本專案採用 [MIT License](LICENSE) 開源授權，歡迎自由使用、修改與分享。
