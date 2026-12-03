"""AuraLink Standalone Windows System Tray Application (AuraLink.exe)."""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

IS_FROZEN = getattr(sys, "frozen", False)
APP_ROOT = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent

if not IS_FROZEN and str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from server.config import DATA_DIR, WEB_DIR, config, get_lan_ips

# Critical for --noconsole / pythonw.exe: redirect None stdout/stderr to server.log
LOG_FILE = DATA_DIR / "server.log"
if sys.stdout is None or sys.stderr is None:
    _log_fh = open(LOG_FILE, "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = _log_fh
    if sys.stderr is None:
        sys.stderr = _log_fh

from PIL import Image
import pystray
import uvicorn

from server.autostart import is_autostart_enabled, set_autostart
from server.main import app as fastapi_app
from server.screen_remote import set_pc_clipboard
from server.tunnel import tunnel_manager


def is_port_in_use(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def main() -> None:
    is_autostart = "--autostart" in sys.argv
    port = int(os.environ.get("AURALINK_PORT", str(config.port)))

    # Single-instance guard: if already running, just open the Host Console (unless --autostart)
    if is_port_in_use(port):
        if not is_autostart:
            webbrowser.open(f"http://127.0.0.1:{port}/host")
        return

    uvi_config = uvicorn.Config(
        fastapi_app,
        host="0.0.0.0",
        port=port,
        log_config=None,
        access_log=False,
    )
    server = uvicorn.Server(uvi_config)

    def _run_server() -> None:
        try:
            server.run()
        except Exception as exc:
            print(f"[AuraLink] Server error: {exc}", flush=True)

    srv_thread = threading.Thread(target=_run_server, daemon=True, name="UvicornServer")
    srv_thread.start()

    # On manual launch, automatically pop open the Host QR Code Console once ready
    if not is_autostart:
        def _open_once_ready() -> None:
            for _ in range(40):
                if is_port_in_use(port):
                    webbrowser.open(f"http://127.0.0.1:{port}/host")
                    return
                time.sleep(0.25)
        threading.Thread(target=_open_once_ready, daemon=True).start()

    icon_png = WEB_DIR / "icon-192.png"
    tray_img = Image.open(icon_png) if icon_png.exists() else Image.new("RGB", (64, 64), (10, 132, 255))

    def on_open_host(_icon, _item) -> None:
        webbrowser.open(f"http://127.0.0.1:{port}/host")

    def on_copy_url(_icon, _item) -> None:
        t = tunnel_manager.get_status()
        url = t.get("public_url") or f"http://{get_lan_ips()[0]}:{port}"
        set_pc_clipboard(url)

    def on_open_uploads(_icon, _item) -> None:
        subprocess.Popen(["explorer", str(config.upload_dir)])

    def on_reconnect_tunnel(_icon, _item) -> None:
        tunnel_manager.stop()
        time.sleep(0.5)
        tunnel_manager.start()

    def on_toggle_autostart(icon, _item) -> None:
        set_autostart(not is_autostart_enabled())
        icon.update_menu()

    def on_quit(icon, _item) -> None:
        tunnel_manager.stop()
        server.should_exit = True
        icon.stop()
        os._exit(0)

    menu = pystray.Menu(
        pystray.MenuItem("開啟配對控制台 (QR Code)", on_open_host, default=True),
        pystray.MenuItem("複製目前遠端網址", on_copy_url),
        pystray.MenuItem("開啟 iPhone 傳入資料夾", on_open_uploads),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("重新連線遠端通道", on_reconnect_tunnel),
        pystray.MenuItem(
            "開機自動背景啟動",
            on_toggle_autostart,
            checked=lambda _item: is_autostart_enabled(),
        ),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("結束 AuraLink", on_quit),
    )

    tray = pystray.Icon(
        "AuraLink",
        tray_img,
        "AuraLink — 電腦 ↔ iPhone 監控與傳檔",
        menu,
    )
    tray.run()


if __name__ == "__main__":
    main()
