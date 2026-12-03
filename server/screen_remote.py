from __future__ import annotations

import ctypes
import ctypes.wintypes as wintypes
import io
import subprocess
from typing import Any

import mss
from PIL import Image, ImageDraw, ImageGrab

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
powrprof = ctypes.windll.powrprof

CREATE_NO_WINDOW = 0x08000000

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
    if not is_interactive_default_desktop() and action in VK_MAP:
        return {
            "ok": False,
            "action": action,
            "isolated": True,
            "message": "目前伺服器在隔離背景視窗中，請關閉後直接雙擊 start.bat 啟動才能控制音樂與音量！",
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

    if action == "sleep":
        powrprof.SetSuspendState(False, True, False)
        return {"ok": True, "action": action, "message": "已讓電腦進入睡眠模式"}

    if action == "display_off":
        user32.SendMessageW(0xFFFF, 0x0112, 0xF170, 2)
        return {"ok": True, "action": action, "message": "已關閉螢幕顯示"}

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
