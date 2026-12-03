from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import io
import subprocess
import threading
import time
from typing import Any

import mss
from PIL import Image, ImageDraw, ImageGrab

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
advapi32 = ctypes.windll.advapi32
powrprof = ctypes.windll.powrprof

CREATE_NO_WINDOW = 0x08000000

# Properly type 64-bit Win32 API signatures so HWND / WPARAM / LPARAM never truncate
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.SendNotifyMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.SendNotifyMessageW.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetDesktopWindow.restype = wintypes.HWND
powrprof.SetSuspendState.argtypes = [wintypes.BOOLEAN, wintypes.BOOLEAN, wintypes.BOOLEAN]
powrprof.SetSuspendState.restype = wintypes.BOOLEAN
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL
advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
advapi32.OpenProcessToken.restype = wintypes.BOOL
advapi32.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p]
advapi32.LookupPrivilegeValueW.restype = wintypes.BOOL
advapi32.AdjustTokenPrivileges.argtypes = [
    wintypes.HANDLE,
    wintypes.BOOL,
    ctypes.c_void_p,
    wintypes.DWORD,
    ctypes.c_void_p,
    ctypes.c_void_p,
]
advapi32.AdjustTokenPrivileges.restype = wintypes.BOOL
kernel32.SetThreadExecutionState.argtypes = [wintypes.DWORD]
kernel32.SetThreadExecutionState.restype = wintypes.DWORD

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002
ES_AWAYMODE_REQUIRED = 0x00000040
INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001

# Windows Virtual-Key Codes
VK_MAP = {
    "volume_up": 0xAF,
    "volume_down": 0xAE,
    "volume_mute": 0xAD,
    "media_play_pause": 0xB3,
    "media_next": 0xB0,
    "media_prev": 0xB1,
    "media_stop": 0xB2,
}

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wintypes.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wintypes.DWORD), ("Privileges", LUID_AND_ATTRIBUTES * 1)]


def _enable_shutdown_privilege() -> bool:
    """Grant SeShutdownPrivilege to current process token (required for SetSuspendState on Windows)."""
    TOKEN_ADJUST_PRIVILEGES = 0x0020
    TOKEN_QUERY = 0x0008
    SE_PRIVILEGE_ENABLED = 0x00000002

    h_token = wintypes.HANDLE()
    h_proc = kernel32.GetCurrentProcess()
    if not advapi32.OpenProcessToken(h_proc, TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY, ctypes.byref(h_token)):
        return False
    try:
        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(luid)):
            return False
        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
        ok = bool(advapi32.AdjustTokenPrivileges(h_token, False, ctypes.byref(tp), 0, None, None))
        return ok and kernel32.GetLastError() == 0
    finally:
        kernel32.CloseHandle(h_token)


def get_desktop_name() -> str:
    try:
        hdesk = user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
        buf = ctypes.create_unicode_buffer(256)
        needed = ctypes.c_uint(0)
        if user32.GetUserObjectInformationW(hdesk, 2, buf, 512, ctypes.byref(needed)):
            return buf.value
    except Exception:
        pass
    return "Unknown"


def is_interactive_default_desktop() -> bool:
    return get_desktop_name().lower() == "default"


def _send_vk(vk_code: int, repeat: int = 1) -> bool:
    """Send media/volume key reliably using Win32 SendInput with extended key flag."""
    scan = user32.MapVirtualKeyW(vk_code, 0)
    sent_total = 0
    for _ in range(repeat):
        inputs = (INPUT * 2)()
        inputs[0].type = INPUT_KEYBOARD
        inputs[0].ki = KEYBDINPUT(
            wVk=vk_code,
            wScan=scan,
            dwFlags=KEYEVENTF_EXTENDEDKEY,
            time=0,
            dwExtraInfo=0,
        )
        inputs[1].type = INPUT_KEYBOARD
        inputs[1].ki = KEYBDINPUT(
            wVk=vk_code,
            wScan=scan,
            dwFlags=KEYEVENTF_EXTENDEDKEY | KEYEVENTF_KEYUP,
            time=0,
            dwExtraInfo=0,
        )
        sent = user32.SendInput(2, ctypes.byref(inputs), ctypes.sizeof(INPUT))
        sent_total += sent
    return sent_total > 0


def _wake_display_now() -> None:
    """Wake sleeping monitor and clear Away Mode hold cleanly."""
    kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_DISPLAY_REQUIRED)
    inputs = (INPUT * 2)()
    inputs[0].type = INPUT_MOUSE
    inputs[0].mi = MOUSEINPUT(dx=1, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_MOVE, time=0, dwExtraInfo=0)
    inputs[1].type = INPUT_MOUSE
    inputs[1].mi = MOUSEINPUT(dx=-1, dy=0, mouseData=0, dwFlags=MOUSEEVENTF_MOVE, time=0, dwExtraInfo=0)
    user32.SendInput(2, ctypes.byref(inputs), ctypes.sizeof(INPUT))
    kernel32.SetThreadExecutionState(ES_CONTINUOUS)


def _enter_away_standby_async() -> None:
    """Lock screen, turn off monitors, and keep PC network-reachable for instant remote wake/restart."""
    def _worker() -> None:
        time.sleep(0.35)
        kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_AWAYMODE_REQUIRED)
        user32.LockWorkStation()
        time.sleep(0.4)
        HWND_BROADCAST = 0xFFFF
        WM_SYSCOMMAND = 0x0112
        SC_MONITORPOWER = 0xF170
        MONITOR_OFF = 2
        hwnd = user32.GetForegroundWindow() or user32.GetDesktopWindow()
        if hwnd:
            user32.PostMessageW(hwnd, WM_SYSCOMMAND, SC_MONITORPOWER, MONITOR_OFF)
        user32.SendNotifyMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, MONITOR_OFF)

    threading.Thread(target=_worker, daemon=True, name="AwayStandby").start()


def _turn_off_display_async() -> None:
    """Turn off monitors cleanly using properly typed 64-bit PostMessageW after a short delay."""
    def _worker() -> None:
        time.sleep(0.35)
        HWND_BROADCAST = 0xFFFF
        WM_SYSCOMMAND = 0x0112
        SC_MONITORPOWER = 0xF170
        MONITOR_OFF = 2
        hwnd = user32.GetForegroundWindow() or user32.GetDesktopWindow()
        if hwnd:
            user32.PostMessageW(hwnd, WM_SYSCOMMAND, SC_MONITORPOWER, MONITOR_OFF)
        user32.SendNotifyMessageW(HWND_BROADCAST, WM_SYSCOMMAND, SC_MONITORPOWER, MONITOR_OFF)

    threading.Thread(target=_worker, daemon=True, name="DisplayOff").start()


def _sleep_pc_async() -> None:
    """Enable SeShutdownPrivilege and suspend PC to Sleep after HTTP response completes."""
    def _worker() -> None:
        time.sleep(0.5)
        _enable_shutdown_privilege()
        ok = bool(powrprof.SetSuspendState(False, False, False))
        if not ok:
            # Fallback via PowerShell .NET Application.SetSuspendState
            subprocess.Popen(
                [
                    "powershell",
                    "-NoProfile",
                    "-WindowStyle",
                    "Hidden",
                    "-Command",
                    "Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.Application]::SetSuspendState('Suspend', $false, $false)",
                ],
                creationflags=CREATE_NO_WINDOW,
            )

    threading.Thread(target=_worker, daemon=True, name="SleepPC").start()


def list_monitors() -> list[dict[str, Any]]:
    with mss.mss() as sct:
        result = []
        for idx, mon in enumerate(sct.monitors):
            result.append(
                {
                    "id": idx,
                    "label": "全部螢幕" if idx == 0 else f"螢幕 {idx}",
                    "width": mon["width"],
                    "height": mon["height"],
                    "left": mon["left"],
                    "top": mon["top"],
                }
            )
        return result


def _make_status_placeholder(width: int = 960, height: int = 540, title: str = "", subtitle: str = "") -> Image.Image:
    img = Image.new("RGB", (width, height), (12, 18, 32))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        [36, 36, width - 36, height - 36],
        radius=20,
        outline=(56, 189, 248),
        width=2,
        fill=(18, 26, 44),
    )
    draw.text((64, height // 2 - 42), title or "Windows Screen Unavailable", fill=(248, 250, 252))
    draw.text((64, height // 2 + 4), subtitle or "Run start.bat directly on your PC desktop.", fill=(148, 163, 184))
    return img


def capture_screen_jpeg(monitor_id: int = 1, max_width: int = 1280, quality: int = 68) -> bytes:
    img: Image.Image | None = None
    mon_box: dict[str, int] | None = None

    try:
        with mss.mss() as sct:
            monitors = sct.monitors
            if monitor_id < 0 or monitor_id >= len(monitors):
                monitor_id = 1 if len(monitors) > 1 else 0
            mon_box = monitors[monitor_id]
            raw = sct.grab(mon_box)
            img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    except Exception:
        pass

    if img is None:
        try:
            if mon_box:
                bbox = (
                    mon_box["left"],
                    mon_box["top"],
                    mon_box["left"] + mon_box["width"],
                    mon_box["top"] + mon_box["height"],
                )
                img = ImageGrab.grab(bbox=bbox, all_screens=True)
            else:
                img = ImageGrab.grab(all_screens=True)
        except Exception:
            if not is_interactive_default_desktop():
                img = _make_status_placeholder(
                    width=min(max_width, 960),
                    height=int(min(max_width, 960) * 9 / 16),
                    title="Isolated Background Session Detected",
                    subtitle="Please double-click start.bat on Windows Desktop to enable screen capture.",
                )
            else:
                img = _make_status_placeholder(
                    width=min(max_width, 960),
                    height=int(min(max_width, 960) * 9 / 16),
                    title="Windows Desktop Locked / UAC Protected",
                    subtitle="Screen capture will resume automatically once unlocked.",
                )

    if max_width > 0 and img.width > max_width:
        ratio = max_width / float(img.width)
        new_h = max(1, int(img.height * ratio))
        img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=max(25, min(quality, 92)), optimize=True)
    return buf.getvalue()


ACTION_LABELS = {
    "volume_up": "音量已調高",
    "volume_down": "音量已調低",
    "volume_mute": "已切換靜音",
    "media_play_pause": "已切換播放 / 暫停",
    "media_next": "已切換下一首",
    "media_prev": "已切換上一首",
    "media_stop": "已停止播放",
}


def execute_remote_action(action: str, steps: int = 1) -> dict[str, Any]:
    action = action.strip().lower()
    if not is_interactive_default_desktop() and action in (*VK_MAP.keys(), "display_off", "lock"):
        return {
            "ok": False,
            "action": action,
            "isolated": True,
            "message": "目前伺服器在隔離背景視窗中，請關閉後直接雙擊 start.bat 啟動才能控制電腦！",
        }

    if action in VK_MAP:
        repeat = max(1, min(int(steps), 10))
        ok = _send_vk(VK_MAP[action], repeat=repeat)
        return {
            "ok": ok,
            "action": action,
            "message": ACTION_LABELS.get(action, f"已執行 {action}") if ok else "發送按鍵失敗",
        }

    if action == "lock":
        ok = bool(user32.LockWorkStation())
        return {"ok": ok, "action": action, "message": "已鎖定電腦螢幕" if ok else "鎖定失敗"}

    if action == "display_off":
        _turn_off_display_async()
        return {"ok": True, "action": action, "message": "正在關閉電腦螢幕顯示"}

    if action == "away_standby":
        _enter_away_standby_async()
        return {"ok": True, "action": action, "message": "已進入遠端待機（鎖定並關閉螢幕，保持連線可隨時喚醒或重啟）"}

    if action == "wake_display":
        _wake_display_now()
        return {"ok": True, "action": action, "message": "已喚醒電腦螢幕"}

    if action == "sleep":
        _sleep_pc_async()
        return {"ok": True, "action": action, "message": "電腦即將進入睡眠模式"}

    if action == "shutdown":
        proc = subprocess.run(
            ["shutdown", "/s", "/t", "10", "/c", "AuraLink 遠端關機：電腦將在 10 秒後關機"],
            capture_output=True,
            text=True,
            encoding="mbcs",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode == 0:
            return {"ok": True, "action": action, "message": "已排程關機：電腦將於 10 秒後關機（可點擊取消）"}
        return {"ok": False, "action": action, "message": f"關機指令失敗：{(proc.stderr or proc.stdout).strip()}"}

    if action == "restart":
        proc = subprocess.run(
            ["shutdown", "/r", "/t", "10", "/c", "AuraLink 遠端重啟：電腦將在 10 秒後重新開機"],
            capture_output=True,
            text=True,
            encoding="mbcs",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode == 0:
            return {"ok": True, "action": action, "message": "已排程重新開機：電腦將於 10 秒後重啟（可點擊取消）"}
        return {"ok": False, "action": action, "message": f"重新開機指令失敗：{(proc.stderr or proc.stdout).strip()}"}

    if action == "cancel_shutdown":
        proc = subprocess.run(
            ["shutdown", "/a"],
            capture_output=True,
            text=True,
            encoding="mbcs",
            errors="replace",
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode == 0:
            return {"ok": True, "action": action, "message": "已成功取消排程中的關機 / 重新開機！"}
        return {"ok": False, "action": action, "message": "目前沒有正在進行中的關機排程"}

    raise ValueError(f"不支援的遠端操作：{action}")


def get_pc_clipboard() -> str:
    try:
        out = subprocess.check_output(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            stderr=subprocess.DEVNULL,
            timeout=3,
            creationflags=CREATE_NO_WINDOW,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return out or ""
    except Exception:
        return ""


def set_pc_clipboard(text: str) -> bool:
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Set-Clipboard -Value ([Console]::In.ReadToEnd())"],
            input=text,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            timeout=3,
            creationflags=CREATE_NO_WINDOW,
            text=True,
            encoding="utf-8",
        )
        return proc.returncode == 0
    except Exception:
        return False
