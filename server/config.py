from __future__ import annotations

import hashlib
import json
import os
import secrets
import socket
import sys
from pathlib import Path
from typing import Any

IS_FROZEN = getattr(sys, "frozen", False)
BUNDLE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent)) if IS_FROZEN else Path(__file__).resolve().parent.parent
BASE_DIR = Path(sys.executable).resolve().parent if IS_FROZEN else Path(__file__).resolve().parent.parent


def _resolve_writable_root() -> Path:
    test_dir = BASE_DIR / "data"
    try:
        test_dir.mkdir(parents=True, exist_ok=True)
        probe = test_dir / ".write_test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
        return BASE_DIR
    except OSError:
        fallback = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "AuraLink"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


RUNTIME_DIR = _resolve_writable_root()
DATA_DIR = RUNTIME_DIR / "data"
BIN_DIR = RUNTIME_DIR / "bin"
WEB_DIR = (BASE_DIR / "web") if (BASE_DIR / "web").exists() else (BUNDLE_DIR / "web")
CONFIG_FILE = DATA_DIR / "config.json"
VERSION_FILE = (BASE_DIR / "version.json") if (BASE_DIR / "version.json").exists() else (BUNDLE_DIR / "version.json")
USAGE_DB_FILE = DATA_DIR / "usage.db"

DATA_DIR.mkdir(parents=True, exist_ok=True)
BIN_DIR.mkdir(parents=True, exist_ok=True)


def _hash_pin(pin: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac(
        "sha256", pin.encode("utf-8"), salt.encode("utf-8"), 120_000
    ).hex()


def get_lan_ips() -> list[str]:
    """Return local LAN IPv4 addresses, prioritizing the primary outbound interface."""
    ips: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            primary = s.getsockname()[0]
            if primary and not primary.startswith("127."):
                ips.append(primary)
    except OSError:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass

    return ips or ["127.0.0.1"]


class ConfigManager:
    def __init__(self) -> None:
        self._data: dict[str, Any] = {}
        self.load()

    def load(self) -> None:
        if CONFIG_FILE.exists():
            try:
                self._data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self._data = {}

        changed = False
        if "secret_key" not in self._data:
            self._data["secret_key"] = secrets.token_hex(32)
            changed = True

        if "port" not in self._data:
            self._data["port"] = 8765
            changed = True

        if "upload_dir" not in self._data:
            default_upload = Path.home() / "Downloads" / "AuraLink_Uploads"
            default_upload.mkdir(parents=True, exist_ok=True)
            self._data["upload_dir"] = str(default_upload)
            changed = True
        else:
            Path(self._data["upload_dir"]).mkdir(parents=True, exist_ok=True)

        if "pin_hash" not in self._data or "pin_salt" not in self._data:
            initial_pin = "".join(secrets.choice("0123456789") for _ in range(4))
            salt = secrets.token_hex(16)
            self._data["pin_salt"] = salt
            self._data["pin_hash"] = _hash_pin(initial_pin, salt)
            self._data["initial_pin"] = initial_pin
            self._data["pin_length"] = len(initial_pin)
            changed = True

        if "device_name" not in self._data:
            self._data["device_name"] = socket.gethostname()
            changed = True

        if "git_remote" not in self._data:
            self._data["git_remote"] = ""
            changed = True

        if "custom_shortcuts" not in self._data:
            self._data["custom_shortcuts"] = []
            changed = True

        if "auto_start_tunnel" not in self._data:
            self._data["auto_start_tunnel"] = True
            changed = True

        if "notify_webhook_url" not in self._data:
            self._data["notify_webhook_url"] = ""
            changed = True

        if "tunnel_token" not in self._data:
            self._data["tunnel_token"] = ""
            changed = True

        if changed:
            self.save()

    def save(self) -> None:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        CONFIG_FILE.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @property
    def secret_key(self) -> str:
        return self._data["secret_key"]

    @property
    def port(self) -> int:
        return int(self._data.get("port", 8765))

    @property
    def upload_dir(self) -> Path:
        p = Path(self._data["upload_dir"])
        p.mkdir(parents=True, exist_ok=True)
        return p

    def set_upload_dir(self, path_str: str) -> Path:
        p = Path(path_str).expanduser().resolve()
        p.mkdir(parents=True, exist_ok=True)
        self._data["upload_dir"] = str(p)
        self.save()
        return p

    @property
    def device_name(self) -> str:
        return self._data.get("device_name", socket.gethostname())

    @property
    def initial_pin(self) -> str | None:
        return self._data.get("initial_pin")

    @property
    def pin_length(self) -> int:
        return int(self._data.get("pin_length", 4))

    @property
    def auto_start_tunnel(self) -> bool:
        return bool(self._data.get("auto_start_tunnel", True))

    def set_auto_start_tunnel(self, enabled: bool) -> None:
        self._data["auto_start_tunnel"] = bool(enabled)
        self.save()

    @property
    def notify_webhook_url(self) -> str:
        return str(self._data.get("notify_webhook_url", "")).strip()

    def set_notify_webhook_url(self, url: str) -> None:
        self._data["notify_webhook_url"] = url.strip()
        self.save()

    @property
    def tunnel_token(self) -> str:
        return str(self._data.get("tunnel_token", "")).strip()

    def set_tunnel_token(self, token: str) -> None:
        self._data["tunnel_token"] = token.strip()
        self.save()

    def verify_pin(self, pin: str) -> bool:
        if not pin:
            return False
        expected = self._data.get("pin_hash", "")
        salt = self._data.get("pin_salt", "")
        return secrets.compare_digest(_hash_pin(pin.strip(), salt), expected)

    def set_pin(self, new_pin: str, keep_visible_on_host: bool = False) -> None:
        pin = new_pin.strip()
        if not pin.isdigit() or not (4 <= len(pin) <= 6):
            raise ValueError("PIN 碼必須為 4 到 6 位數字")
        salt = secrets.token_hex(16)
        self._data["pin_salt"] = salt
        self._data["pin_hash"] = _hash_pin(pin, salt)
        self._data["pin_length"] = len(pin)
        self._data["initial_pin"] = pin if keep_visible_on_host else None
        self.save()

    def get_version_info(self) -> dict[str, Any]:
        if VERSION_FILE.exists():
            try:
                return json.loads(VERSION_FILE.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                pass
        return {"name": "AuraLink", "version": "1.0.0", "build": 1, "changelog": []}

    def get_public_config(self) -> dict[str, Any]:
        return {
            "device_name": self.device_name,
            "port": self.port,
            "upload_dir": str(self.upload_dir),
            "pin_length": self.pin_length,
            "version": self.get_version_info(),
        }


config = ConfigManager()
