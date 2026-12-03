from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from datetime import date
from typing import Any

from .config import BASE_DIR, IS_FROZEN, VERSION_FILE, config

CREATE_NO_WINDOW = 0x08000000


def _run_git(args: list[str], timeout: int = 20) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        output = (proc.stdout + "\n" + proc.stderr).strip()
        return proc.returncode == 0, output
    except Exception as e:
        return False, str(e)


def get_update_status() -> dict[str, Any]:
    ver = config.get_version_info()
    is_git_repo = (BASE_DIR / ".git").exists()
    git_remote = ""
    git_branch = ""
    if is_git_repo:
        ok, out = _run_git(["remote", "get-url", "origin"])
        if ok:
            git_remote = out.strip()
        ok_b, out_b = _run_git(["rev-parse", "--abbrev-ref", "HEAD"])
        if ok_b:
            git_branch = out_b.strip()

    return {
        "version": ver.get("version", "1.0.0"),
        "build": ver.get("build", 1),
        "updated_at": ver.get("updated_at", ""),
        "changelog": ver.get("changelog", []),
        "is_git_repo": is_git_repo,
        "git_remote": git_remote or config._data.get("git_remote", ""),
        "git_branch": git_branch,
        "project_dir": str(BASE_DIR),
    }


def bump_local_build(note: str = "更新本地功能並同步至 iPhone") -> dict[str, Any]:
    """Increment build number in version.json so iPhone PWA immediately refreshes cache."""
    ver = config.get_version_info()
    ver["build"] = int(ver.get("build", 1)) + 1
    ver["updated_at"] = date.today().isoformat()
    if note.strip():
        changelog = ver.get("changelog", [])
        changelog.insert(
            0,
            {
                "version": f"{ver.get('version', '1.0.0')} (Build {ver['build']})",
                "date": ver["updated_at"],
                "notes": [note.strip()],
            },
        )
        ver["changelog"] = changelog[:25]
    VERSION_FILE.write_text(json.dumps(ver, ensure_ascii=False, indent=2), encoding="utf-8")
    return ver


def configure_git_remote(remote_url: str) -> dict[str, Any]:
    url = remote_url.strip()
    if not url:
        raise ValueError("請輸入有效的 Git 儲存庫網址")
    if not (BASE_DIR / ".git").exists():
        _run_git(["init"])
    ok, _ = _run_git(["remote", "get-url", "origin"])
    if ok:
        ok2, out2 = _run_git(["remote", "set-url", "origin", url])
    else:
        ok2, out2 = _run_git(["remote", "add", "origin", url])
    if not ok2:
        raise RuntimeError(f"設定 Git Remote 失敗：{out2}")
    config._data["git_remote"] = url
    config.save()
    return {"ok": True, "git_remote": url}


def pull_git_update() -> dict[str, Any]:
    if not (BASE_DIR / ".git").exists():
        return {"ok": False, "message": "此專案尚未連結遠端 Git 儲存庫，可直接修改程式碼後點擊「推送更新至 iPhone」即可無限更新！"}

    ok_remote, _ = _run_git(["remote", "get-url", "origin"])
    if not ok_remote:
        return {"ok": False, "message": "尚未設定遠端 Git 網址（origin）。"}

    ok, out = _run_git(["pull", "--ff-only"], timeout=45)
    if not ok:
        return {"ok": False, "message": f"Git 拉取失敗：{out}"}

    # Re-install requirements if updated
    req_file = BASE_DIR / "requirements.txt"
    if req_file.exists():
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "-q", "-r", str(req_file)],
            cwd=str(BASE_DIR),
            creationflags=CREATE_NO_WINDOW,
            timeout=120,
        )

    bump_local_build("已從 Git 遠端同步最新更新")
    return {"ok": True, "message": f"更新完成！{out}", "restart_recommended": True}


def trigger_server_restart() -> None:
    """Spawn a fresh background tray/exe instance and exit current process cleanly."""
    def _restart() -> None:
        time.sleep(0.8)
        exe_candidate = BASE_DIR / "AuraLink.exe"
        pythonw = BASE_DIR / ".venv" / "Scripts" / "pythonw.exe"
        tray_script = BASE_DIR / "tray_app.py"
        if IS_FROZEN:
            args = [str(sys.executable), "--autostart"]
        elif exe_candidate.exists():
            args = [str(exe_candidate), "--autostart"]
        elif pythonw.exists() and tray_script.exists():
            args = [str(pythonw), str(tray_script), "--autostart"]
        else:
            args = [sys.executable, "-m", "uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", str(config.port)]
        subprocess.Popen(
            args,
            cwd=str(BASE_DIR),
            creationflags=subprocess.CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW,
        )
        os._exit(0)

    threading.Thread(target=_restart, daemon=True).start()
