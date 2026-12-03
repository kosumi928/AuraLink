from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from .config import BIN_DIR, config

CREATE_NO_WINDOW = 0x08000000
CLOUDFLARED_URL = (
    "https://github.com/cloudflare/cloudflared/releases/latest/download/"
    "cloudflared-windows-amd64.exe"
)
TRYCLOUDFLARE_RE = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")


def _push_url_notification(url: str) -> None:
    """Optionally push the latest tunnel URL to iPhone via ntfy.sh or Discord/custom webhook."""
    target = config.notify_webhook_url
    if not target:
        return
    try:
        title = f"AuraLink ({config.device_name}) 已上線"
        msg = f"電腦已啟動連線，點擊開啟：{url}"
        if "discord.com/api/webhooks" in target or "discordapp.com/api/webhooks" in target:
            payload = json.dumps({"content": f"🖥️ **{title}**\n{url}"}).encode("utf-8")
            req = urllib.request.Request(
                target,
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "AuraLink/1.4"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=10).read()
        elif "ntfy.sh/" in target or not target.startswith("http"):
            ntfy_url = target if target.startswith("http") else f"https://ntfy.sh/{target.lstrip('/')}"
            req = urllib.request.Request(
                ntfy_url,
                data=msg.encode("utf-8"),
                headers={
                    "Title": "AuraLink PC Online",
                    "Click": url,
                    "Tags": "computer,iphone",
                    "User-Agent": "AuraLink/1.4",
                },
                method="POST",
            )
            urllib.request.urlopen(req, timeout=10).read()
        else:
            payload = json.dumps({"event": "tunnel_online", "device": config.device_name, "url": url}).encode("utf-8")
            req = urllib.request.Request(
                target,
                data=payload,
                headers={"Content-Type": "application/json", "User-Agent": "AuraLink/1.4"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=10).read()
    except Exception:
        pass


class CloudflareTunnelManager:
    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._proc: subprocess.Popen[str] | None = None
        self._status: str = "stopped"  # stopped | downloading | starting | running | reconnecting | error
        self._public_url: str | None = None
        self._error: str | None = None
        self._logs: list[str] = []
        self._desired_running: bool = False
        self._worker_running: bool = False

    def _find_binary(self) -> Path | None:
        local_bin = BIN_DIR / "cloudflared.exe"
        if local_bin.exists() and local_bin.stat().st_size > 1_000_000:
            return local_bin
        in_path = shutil.which("cloudflared")
        if in_path:
            return Path(in_path)
        return None

    def _snapshot_unlocked(self) -> dict[str, Any]:
        return {
            "status": self._status,
            "public_url": self._public_url,
            "error": self._error,
            "installed": self._find_binary() is not None,
            "auto_start": config.auto_start_tunnel,
            "has_fixed_token": bool(config.tunnel_token),
            "recent_logs": self._logs[-8:],
        }

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return self._snapshot_unlocked()

    def start(self) -> dict[str, Any]:
        should_spawn = False
        with self._lock:
            self._desired_running = True
            if not self._worker_running:
                self._worker_running = True
                self._status = "starting"
                self._error = None
                self._public_url = None
                self._logs = []
                should_spawn = True
            snap = self._snapshot_unlocked()

        if should_spawn:
            threading.Thread(target=self._supervise_loop, daemon=True, name="CloudflareTunnelWatchdog").start()
        return snap

    def _ensure_binary(self) -> Path | None:
        binary = self._find_binary()
        if binary:
            return binary
        with self._lock:
            self._status = "downloading"
            self._logs.append("正在自動下載官方 cloudflared.exe...")
        try:
            target = BIN_DIR / "cloudflared.exe"
            tmp = BIN_DIR / "cloudflared.exe.tmp"
            req = urllib.request.Request(
                CLOUDFLARED_URL,
                headers={"User-Agent": "AuraLink-PC-Bridge/1.4"},
            )
            with urllib.request.urlopen(req, timeout=90) as resp, open(tmp, "wb") as out:
                shutil.copyfileobj(resp, out)
            tmp.replace(target)
            with self._lock:
                self._logs.append("cloudflared 下載完成，正在建立加密通道...")
            return target
        except Exception as e:
            with self._lock:
                self._status = "error"
                self._error = f"自動下載 cloudflared 失敗：{e}"
            return None

    def _supervise_loop(self) -> None:
        """Keep the Cloudflare tunnel alive and auto-reconnect after network drops or PC sleep/wake."""
        retry_delay = 3
        try:
            while True:
                with self._lock:
                    if not self._desired_running:
                        break

                binary = self._ensure_binary()
                if not binary:
                    time.sleep(10)
                    continue

                fixed_token = config.tunnel_token
                if fixed_token:
                    cmd = [str(binary), "tunnel", "--no-autoupdate", "run", "--token", fixed_token]
                else:
                    cmd = [
                        str(binary),
                        "tunnel",
                        "--no-autoupdate",
                        "--url",
                        f"http://127.0.0.1:{config.port}",
                    ]

                with self._lock:
                    self._status = "starting"
                    self._public_url = "固定自訂網域 (Cloudflare Tunnel Token)" if fixed_token else None
                    self._error = None

                try:
                    proc = subprocess.Popen(
                        cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        creationflags=CREATE_NO_WINDOW,
                    )
                    with self._lock:
                        self._proc = proc
                        if fixed_token:
                            self._status = "running"

                    assert proc.stdout is not None
                    for line in proc.stdout:
                        clean = line.strip()
                        if not clean:
                            continue
                        new_url = None
                        with self._lock:
                            self._logs.append(clean[-200:])
                            if len(self._logs) > 40:
                                self._logs = self._logs[-40:]
                            if not fixed_token:
                                match = TRYCLOUDFLARE_RE.search(clean)
                                if match and not self._public_url:
                                    self._public_url = match.group(0)
                                    self._status = "running"
                                    retry_delay = 3
                                    new_url = self._public_url
                        if new_url:
                            threading.Thread(target=_push_url_notification, args=(new_url,), daemon=True).start()

                    proc.wait(timeout=3)
                except Exception as e:
                    with self._lock:
                        self._error = f"通道異常：{e}"

                with self._lock:
                    self._proc = None
                    if not self._desired_running:
                        self._status = "stopped"
                        self._public_url = None
                        break
                    self._status = "reconnecting"
                    self._public_url = None
                    self._logs.append(f"通道中斷（可能剛從睡眠喚醒或網路波動），{retry_delay} 秒後自動重連...")

                # Sleep in small slices so stop() responds immediately
                for _ in range(retry_delay * 2):
                    with self._lock:
                        if not self._desired_running:
                            break
                    time.sleep(0.5)
                retry_delay = min(retry_delay + 3, 20)
        finally:
            with self._lock:
                self._worker_running = False
                if not self._desired_running:
                    self._status = "stopped"
                    self._public_url = None

    def stop(self) -> dict[str, Any]:
        with self._lock:
            self._desired_running = False
            proc = self._proc
            self._proc = None
            self._status = "stopped"
            self._public_url = None
            self._error = None
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=3)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        return self.get_status()


tunnel_manager = CloudflareTunnelManager()
