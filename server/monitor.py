from __future__ import annotations

import platform
import subprocess
import threading
import time
from collections import deque
from typing import Any

import psutil

CREATE_NO_WINDOW = 0x08000000


def _query_nvidia_gpu() -> list[dict[str, Any]]:
    try:
        out = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            stderr=subprocess.DEVNULL,
            timeout=2,
            creationflags=CREATE_NO_WINDOW,
            text=True,
        )
        gpus = []
        for line in out.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) >= 5:
                gpus.append(
                    {
                        "name": parts[0],
                        "utilization": _safe_float(parts[1]),
                        "memory_used_mb": _safe_float(parts[2]),
                        "memory_total_mb": _safe_float(parts[3]),
                        "temperature_c": _safe_float(parts[4]),
                    }
                )
        return gpus
    except Exception:
        return []


def _safe_float(val: str) -> float:
    try:
        return float(val)
    except (ValueError, TypeError):
        return 0.0


class SystemMonitor:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._running = False
        self._thread: threading.Thread | None = None
        self._latest: dict[str, Any] = {}
        self._history: deque[dict[str, Any]] = deque(maxlen=60)
        self._prev_net = psutil.net_io_counters()
        self._prev_disk = psutil.disk_io_counters()
        self._prev_ts = time.monotonic()
        self._gpu_cache: list[dict[str, Any]] = []
        self._gpu_last_ts = 0.0
        self._cpu_brand = self._get_cpu_brand()
        # Prime psutil cpu_percent
        psutil.cpu_percent(interval=None)
        psutil.cpu_percent(interval=None, percpu=True)

    @staticmethod
    def _get_cpu_brand() -> str:
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE,
                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0",
            ) as key:
                return str(winreg.QueryValueEx(key, "ProcessorNameString")[0]).strip()
        except Exception:
            return platform.processor() or "Windows CPU"

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._collect_once()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="SystemMonitor")
        self._thread.start()

    def stop(self) -> None:
        self._running = False

    def _loop(self) -> None:
        while self._running:
            time.sleep(1.5)
            try:
                self._collect_once()
            except Exception:
                pass

    def _collect_once(self) -> None:
        now = time.monotonic()
        dt = max(now - self._prev_ts, 0.2)

        cpu_total = psutil.cpu_percent(interval=None)
        cpu_per_core = psutil.cpu_percent(interval=None, percpu=True)
        cpu_freq = psutil.cpu_freq()

        mem = psutil.virtual_memory()
        swap = psutil.swap_memory()

        net = psutil.net_io_counters()
        net_down_bps = max(0.0, (net.bytes_recv - self._prev_net.bytes_recv) / dt)
        net_up_bps = max(0.0, (net.bytes_sent - self._prev_net.bytes_sent) / dt)
        self._prev_net = net

        disk_io = psutil.disk_io_counters()
        disk_read_bps = 0.0
        disk_write_bps = 0.0
        if disk_io and self._prev_disk:
            disk_read_bps = max(0.0, (disk_io.read_bytes - self._prev_disk.read_bytes) / dt)
            disk_write_bps = max(0.0, (disk_io.write_bytes - self._prev_disk.write_bytes) / dt)
        self._prev_disk = disk_io
        self._prev_ts = now

        # Query GPU every 2 seconds
        if now - self._gpu_last_ts >= 2.0:
            self._gpu_cache = _query_nvidia_gpu()
            self._gpu_last_ts = now

        disks = []
        for part in psutil.disk_partitions(all=False):
            if "cdrom" in part.opts.lower() or not part.fstype:
                continue
            try:
                usage = psutil.disk_usage(part.mountpoint)
                disks.append(
                    {
                        "device": part.device,
                        "mountpoint": part.mountpoint,
                        "fstype": part.fstype,
                        "total_gb": round(usage.total / (1024**3), 1),
                        "used_gb": round(usage.used / (1024**3), 1),
                        "free_gb": round(usage.free / (1024**3), 1),
                        "percent": round(usage.percent, 1),
                    }
                )
            except (PermissionError, OSError):
                continue

        battery_info = None
        try:
            batt = psutil.sensors_battery()
            if batt is not None:
                battery_info = {
                    "percent": round(batt.percent, 1),
                    "power_plugged": bool(batt.power_plugged),
                    "secsleft": batt.secsleft if batt.secsleft not in (-1, -2) else None,
                }
        except Exception:
            pass

        boot_time = psutil.boot_time()
        uptime_seconds = int(time.time() - boot_time)

        gpu_primary_util = self._gpu_cache[0]["utilization"] if self._gpu_cache else 0.0

        snapshot = {
            "timestamp": int(time.time()),
            "system": {
                "hostname": platform.node(),
                "os": f"{platform.system()} {platform.release()}",
                "os_version": platform.version(),
                "cpu_brand": self._cpu_brand,
                "uptime_seconds": uptime_seconds,
                "boot_time": int(boot_time),
            },
            "cpu": {
                "percent": round(cpu_total, 1),
                "per_core": [round(c, 1) for c in cpu_per_core],
                "cores_physical": psutil.cpu_count(logical=False) or 1,
                "cores_logical": psutil.cpu_count(logical=True) or 1,
                "freq_mhz": round(cpu_freq.current, 0) if cpu_freq else 0,
            },
            "memory": {
                "percent": round(mem.percent, 1),
                "used_gb": round(mem.used / (1024**3), 2),
                "total_gb": round(mem.total / (1024**3), 2),
                "available_gb": round(mem.available / (1024**3), 2),
                "swap_percent": round(swap.percent, 1),
            },
            "gpu": self._gpu_cache,
            "disks": disks,
            "disk_io": {
                "read_bps": round(disk_read_bps, 1),
                "write_bps": round(disk_write_bps, 1),
            },
            "network": {
                "down_bps": round(net_down_bps, 1),
                "up_bps": round(net_up_bps, 1),
                "total_recv_gb": round(net.bytes_recv / (1024**3), 2),
                "total_sent_gb": round(net.bytes_sent / (1024**3), 2),
            },
            "battery": battery_info,
        }

        point = {
            "t": snapshot["timestamp"],
            "cpu": snapshot["cpu"]["percent"],
            "ram": snapshot["memory"]["percent"],
            "gpu": round(gpu_primary_util, 1),
            "down_kbps": round(net_down_bps / 1024, 1),
            "up_kbps": round(net_up_bps / 1024, 1),
        }

        with self._lock:
            self._latest = snapshot
            self._history.append(point)

    def get_snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._latest)

    def get_history(self) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._history)

    def get_top_processes(self, sort_by: str = "memory", limit: int = 15) -> list[dict[str, Any]]:
        procs: list[dict[str, Any]] = []
        cpu_count = psutil.cpu_count(logical=True) or 1
        for p in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent", "status"]):
            try:
                info = p.info
                if info["pid"] == 0 or not info["name"]:
                    continue
                mem_mb = (info["memory_info"].rss / (1024**2)) if info["memory_info"] else 0.0
                cpu_pct = (info["cpu_percent"] or 0.0) / cpu_count
                procs.append(
                    {
                        "pid": info["pid"],
                        "name": info["name"],
                        "cpu_percent": round(min(cpu_pct, 100.0), 1),
                        "memory_mb": round(mem_mb, 1),
                        "status": info["status"] or "",
                    }
                )
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue

        if sort_by == "cpu":
            procs.sort(key=lambda x: (x["cpu_percent"], x["memory_mb"]), reverse=True)
        else:
            procs.sort(key=lambda x: (x["memory_mb"], x["cpu_percent"]), reverse=True)
        return procs[:limit]


monitor = SystemMonitor()
