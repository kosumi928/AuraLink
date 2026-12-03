from __future__ import annotations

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


class CloudflareTunnelManager:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._status: str = "stopped"  # stopped | downloading | starting | running | error
        self._public_url: str | None = None
        self._error: str | None = None
        self._logs: list[str] = []

    def _find_binary(self) -> Path | None:
        local_bin = BIN_DIR / "cloudflared.exe"
        if local_bin.exists() and local_bin.stat().st_size > 1_000_000:
            return local_bin
        in_path = shutil.which("cloudflared")
        if in_path:
            return Path(in_path)
        return None

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            # Check if process died unexpectedly
            if self._proc and self._proc.poll() is not None and self._status in ("starting", "running"):
                self._status = "stopped"
                self._public_url = None
                self._proc = None
            return {
                "status": self._status,
                "public_url": self._public_url,
                "error": self._error,
                "installed": self._find_binary() is not None,
                "recent_logs": self._logs[-8:],
            }

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._status in ("downloading", "starting", "running"):
                return self.get_status()
            self._status = "starting"
            self._error = None
            self._public_url = None
            self._logs = []

        threading.Thread(target=self._run_worker, daemon=True, name="CloudflareTunnel").start()
        return self.get_status()

    def _run_worker(self) -> None:
        binary = self._find_binary()
        if not binary:
            with self._lock:
                self._status = "downloading"
                self._logs.append("正在自動下載官方 cloudflared.exe...")
            try:
                target = BIN_DIR / "cloudflared.exe"
                tmp = BIN_DIR / "cloudflared.exe.tmp"
                req = urllib.request.Request(
                    CLOUDFLARED_URL,
                    headers={"User-Agent": "AuraLink-PC-Bridge/1.0"},
                )
                with urllib.request.urlopen(req, timeout=90) as resp, open(tmp, "wb") as out:
                    shutil.copyfileobj(resp, out)
                tmp.replace(target)
                binary = target
                with self._lock:
                    self._logs.append("cloudflared 下載完成，正在建立加密通道...")
            except Exception as e:
                with self._lock:
                    self._status = "error"
                    self._error = f"自動下載 cloudflared 失敗：{e}"
                return

        with self._lock:
            self._status = "starting"

        try:
            cmd = [
                str(binary),
                "tunnel",
                "--no-autoupdate",
                "--url",
                f"http://127.0.0.1:{config.port}",
            ]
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

            assert proc.stdout is not None
            for line in proc.stdout:
                clean = line.strip()
                if not clean:
                    continue
                with self._lock:
                    self._logs.append(clean[-200:])
                    if len(self._logs) > 40:
                        self._logs = self._logs[-40:]
                    match = TRYCLOUDFLARE_RE.search(clean)
                    if match and not self._public_url:
                        self._public_url = match.group(0)
                        self._status = "running"

            # Process exited
            with self._lock:
                if self._status != "stopped":
                    if not self._public_url:
                        self._status = "error"
                        self._error = "Cloudflare 通道已中斷，請檢查網路連線後重試"
                    else:
                        self._status = "stopped"
                self._public_url = None
                self._proc = None
        except Exception as e:
            with self._lock:
                self._status = "error"
                self._error = f"啟動通道失敗：{e}"
                self._proc = None

    def stop(self) -> dict[str, Any]:
        with self._lock:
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
