from __future__ import annotations

import socket
import subprocess
import sys
import time
import winreg
from pathlib import Path
from typing import Any

import psutil

from .config import BASE_DIR, IS_FROZEN

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
APP_REG_NAME = "AuraLinkPCBridge"
CREATE_NO_WINDOW = 0x08000000

_wol_cache: dict[str, Any] | None = None
_wol_cache_ts: float = 0.0


def get_startup_command() -> str:
    if IS_FROZEN:
        return f'"{Path(sys.executable).resolve()}" --autostart'
    exe_candidate = BASE_DIR / "AuraLink.exe"
    if exe_candidate.exists():
        return f'"{exe_candidate}" --autostart'
    pythonw = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"
    tray_script = BASE_DIR / "tray_app.py"
    return f'"{pythonw}" "{tray_script}" --autostart'


def is_autostart_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, APP_REG_NAME)
            s = str(val).lower()
            return bool(val and ("auralink.exe" in s or "tray_app.py" in s))
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_autostart(enabled: bool) -> dict[str, Any]:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                cmd = get_startup_command()
                winreg.SetValueEx(key, APP_REG_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, APP_REG_NAME)
                except FileNotFoundError:
                    pass
        return {"ok": True, "enabled": is_autostart_enabled()}
    except Exception as e:
        return {"ok": False, "enabled": is_autostart_enabled(), "error": str(e)}


def get_wol_info() -> dict[str, Any]:
    """Return primary network adapter MAC addresses and Wake-on-LAN readiness (cached 60s)."""
    global _wol_cache, _wol_cache_ts
    now = time.monotonic()
    if _wol_cache is not None and (now - _wol_cache_ts) < 60.0:
        return _wol_cache

    adapters: list[dict[str, str]] = []
    stats = psutil.net_if_stats()
    addrs = psutil.net_if_addrs()

    for name, snics in addrs.items():
        st = stats.get(name)
        if not st or not st.isup:
            continue
        lower_name = name.lower()
        if any(skip in lower_name for skip in ("loopback", "vethernet", "radmin", "wsl", "bluetooth", "virtual", "teredo", "isatap")):
            continue
        mac = ""
        ipv4 = ""
        for a in snics:
            if a.family == psutil.AF_LINK and a.address and a.address != "00-00-00-00-00-00":
                candidate = a.address.replace("-", ":").upper()
                if len(candidate) == 17:
                    mac = candidate
            elif a.family == socket.AF_INET and a.address and not a.address.startswith("127."):
                ipv4 = a.address
        if mac:
            adapters.append({"name": name, "mac": mac, "ip": ipv4})

    wake_armed: list[str] = []
    try:
        out = subprocess.check_output(
            ["powercfg", "/devicequery", "wake_armed"],
            stderr=subprocess.DEVNULL,
            timeout=3,
            creationflags=CREATE_NO_WINDOW,
            text=True,
            encoding="mbcs",
            errors="replace",
        )
        wake_armed = [line.strip() for line in out.splitlines() if line.strip() and line.strip().upper() != "NONE"]
    except Exception:
        pass

    result = {
        "adapters": adapters,
        "primary_mac": adapters[0]["mac"] if adapters else "",
        "wake_armed_devices": wake_armed[:8],
    }
    _wol_cache = result
    _wol_cache_ts = now
    return result
