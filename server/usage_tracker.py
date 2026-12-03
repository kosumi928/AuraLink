from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import sqlite3
import threading
import time
from datetime import date, timedelta
from typing import Any

import psutil

from .config import USAGE_DB_FILE

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]


def get_idle_seconds() -> float:
    try:
        lii = LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if user32.GetLastInputInfo(ctypes.byref(lii)):
            millis = kernel32.GetTickCount() - lii.dwTime
            if millis < 0:
                millis = 0
            return millis / 1000.0
    except Exception:
        pass
    return 0.0


def get_foreground_app() -> tuple[str, str]:
    """Return (process_name, window_title) of the currently focused Windows window."""
    try:
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return ("Desktop", "桌面")
        length = user32.GetWindowTextLengthW(hwnd)
        buf = ctypes.create_unicode_buffer(max(length + 1, 1))
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()

        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        proc_name = "Unknown"
        if pid.value:
            try:
                proc_name = psutil.Process(pid.value).name()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                proc_name = f"PID-{pid.value}"
        return (proc_name, title or proc_name)
    except Exception:
        return ("Unknown", "")


FRIENDLY_NAMES: dict[str, str] = {
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Firefox",
    "code.exe": "VS Code",
    "explorer.exe": "檔案總管 / 桌面",
    "line.exe": "LINE",
    "discord.exe": "Discord",
    "spotify.exe": "Spotify",
    "wechat.exe": "WeChat",
    "telegram.exe": "Telegram",
    "notepad.exe": "記事本",
    "windowsterminal.exe": "Windows 終端機",
    "powershell.exe": "PowerShell",
    "cmd.exe": "命令提示字元",
    "winword.exe": "Microsoft Word",
    "excel.exe": "Microsoft Excel",
    "powerpnt.exe": "Microsoft PowerPoint",
    "steam.exe": "Steam",
    "steamwebhelper.exe": "Steam",
    "obs64.exe": "OBS Studio",
    "antigravity.exe": "Antigravity",
    "__IDLE__": "閒置 / 離開電腦",
}


def friendly_app_name(proc_name: str) -> str:
    lower = proc_name.lower()
    if lower in FRIENDLY_NAMES:
        return FRIENDLY_NAMES[lower]
    if proc_name == "__IDLE__":
        return FRIENDLY_NAMES["__IDLE__"]
    return proc_name[:-4] if lower.endswith(".exe") else proc_name


class UsageTracker:
    POLL_INTERVAL = 2
    IDLE_THRESHOLD_SECONDS = 180  # 3 minutes without input -> Idle

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running = False
        self._thread: threading.Thread | None = None
        self._pending: dict[tuple[str, str], dict[str, Any]] = {}
        self._current_app = "Desktop"
        self._current_title = "桌面"
        self._is_idle = False
        self._init_db()

    def _init_db(self) -> None:
        with sqlite3.connect(USAGE_DB_FILE) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS app_usage (
                    day TEXT NOT NULL,
                    app_name TEXT NOT NULL,
                    seconds INTEGER NOT NULL DEFAULT 0,
                    last_title TEXT DEFAULT '',
                    last_seen INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (day, app_name)
                )
                """
            )
            conn.commit()

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, daemon=True, name="UsageTracker")
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self._flush()

    def _loop(self) -> None:
        ticks = 0
        while self._running:
            time.sleep(self.POLL_INTERVAL)
            try:
                idle_sec = get_idle_seconds()
                today = date.today().isoformat()
                now_ts = int(time.time())

                if idle_sec >= self.IDLE_THRESHOLD_SECONDS:
                    app = "__IDLE__"
                    title = "目前無鍵鼠操作"
                    is_idle = True
                else:
                    app, title = get_foreground_app()
                    is_idle = False

                with self._lock:
                    self._current_app = app
                    self._current_title = title
                    self._is_idle = is_idle
                    key = (today, app)
                    entry = self._pending.get(key)
                    if entry:
                        entry["seconds"] += self.POLL_INTERVAL
                        entry["last_title"] = title[:160]
                        entry["last_seen"] = now_ts
                    else:
                        self._pending[key] = {
                            "seconds": self.POLL_INTERVAL,
                            "last_title": title[:160],
                            "last_seen": now_ts,
                        }

                ticks += 1
                if ticks >= 5:  # flush every ~10s
                    self._flush()
                    ticks = 0
            except Exception:
                pass

    def _flush(self) -> None:
        with self._lock:
            if not self._pending:
                return
            items = list(self._pending.items())
            self._pending.clear()

        try:
            with sqlite3.connect(USAGE_DB_FILE) as conn:
                for (day, app_name), data in items:
                    conn.execute(
                        """
                        INSERT INTO app_usage (day, app_name, seconds, last_title, last_seen)
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(day, app_name) DO UPDATE SET
                            seconds = seconds + excluded.seconds,
                            last_title = excluded.last_title,
                            last_seen = excluded.last_seen
                        """,
                        (day, app_name, data["seconds"], data["last_title"], data["last_seen"]),
                    )
                conn.commit()
        except Exception:
            pass

    def get_current(self) -> dict[str, Any]:
        with self._lock:
            return {
                "app": self._current_app,
                "display_name": friendly_app_name(self._current_app),
                "window_title": self._current_title,
                "is_idle": self._is_idle,
            }

    def get_daily_report(self, target_day: str | None = None) -> dict[str, Any]:
        self._flush()
        day = target_day or date.today().isoformat()
        apps: list[dict[str, Any]] = []
        active_seconds = 0
        idle_seconds = 0

        with sqlite3.connect(USAGE_DB_FILE) as conn:
            rows = conn.execute(
                """
                SELECT app_name, seconds, last_title, last_seen
                FROM app_usage
                WHERE day = ?
                ORDER BY seconds DESC
                """,
                (day,),
            ).fetchall()

        for app_name, seconds, last_title, last_seen in rows:
            if app_name == "__IDLE__":
                idle_seconds += seconds
            else:
                active_seconds += seconds
                apps.append(
                    {
                        "app_name": app_name,
                        "display_name": friendly_app_name(app_name),
                        "seconds": seconds,
                        "last_title": last_title or "",
                        "last_seen": last_seen,
                    }
                )

        # Compute percentages
        denom = max(active_seconds, 1)
        for item in apps:
            item["percent"] = round((item["seconds"] / denom) * 100, 1)

        # 7-day trend
        start_day = (date.today() - timedelta(days=6)).isoformat()
        with sqlite3.connect(USAGE_DB_FILE) as conn:
            trend_rows = conn.execute(
                """
                SELECT day, SUM(CASE WHEN app_name != '__IDLE__' THEN seconds ELSE 0 END) as active_sec
                FROM app_usage
                WHERE day >= ?
                GROUP BY day
                ORDER BY day ASC
                """,
                (start_day,),
            ).fetchall()
        trend_map = {r[0]: r[1] for r in trend_rows}
        trend = []
        for i in range(6, -1, -1):
            d = (date.today() - timedelta(days=i)).isoformat()
            trend.append({"day": d, "label": d[5:], "active_seconds": int(trend_map.get(d, 0))})

        return {
            "day": day,
            "current": self.get_current(),
            "active_seconds": active_seconds,
            "idle_seconds": idle_seconds,
            "apps": apps[:20],
            "trend_7d": trend,
        }


usage_tracker = UsageTracker()
