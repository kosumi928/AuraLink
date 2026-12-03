from __future__ import annotations

import asyncio
import io
import mimetypes
import os
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import qrcode
from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .auth import (
    COOKIE_NAME,
    check_rate_limit,
    clear_failed_attempts,
    connected_devices,
    create_token,
    is_localhost_request,
    record_failed_attempt,
    require_auth,
    require_localhost,
    verify_websocket_auth,
)
from .autostart import get_wol_info, is_autostart_enabled, set_autostart
from .config import WEB_DIR, config, get_lan_ips
from .files import (
    create_folder,
    delete_path,
    get_or_create_thumbnail,
    list_directory,
    resolve_path,
    save_upload_chunk,
    save_uploaded_file,
)
from .monitor import monitor
from .screen_remote import (
    capture_screen_jpeg,
    execute_remote_action,
    get_desktop_name,
    get_pc_clipboard,
    is_interactive_default_desktop,
    list_monitors,
    set_pc_clipboard,
)
from .tunnel import tunnel_manager
from .updater import (
    bump_local_build,
    configure_git_remote,
    get_update_status,
    pull_git_update,
    trigger_server_restart,
)
from .usage_tracker import usage_tracker


@asynccontextmanager
async def lifespan(_app: FastAPI):
    monitor.start()
    usage_tracker.start()
    if config.auto_start_tunnel and os.environ.get("AURALINK_NO_AUTO_TUNNEL") != "1":
        tunnel_manager.start()
    yield
    tunnel_manager.stop()
    usage_tracker.stop()
    monitor.stop()


app = FastAPI(title="AuraLink PC-iPhone Bridge", lifespan=lifespan)

# Mount static CSS/JS assets
(WEB_DIR / "css").mkdir(parents=True, exist_ok=True)
(WEB_DIR / "js").mkdir(parents=True, exist_ok=True)
app.mount("/css", StaticFiles(directory=str(WEB_DIR / "css")), name="css")
app.mount("/js", StaticFiles(directory=str(WEB_DIR / "js")), name="js")


# ---------- Pydantic Models ----------

class LoginRequest(BaseModel):
    pin: str
    device_label: str = "iPhone"
    remember: bool = True


class PinChangeRequest(BaseModel):
    new_pin: str
    keep_visible_on_host: bool = True


class UploadDirRequest(BaseModel):
    path: str


class RemoteActionRequest(BaseModel):
    action: str
    steps: int = 1


class ClipboardRequest(BaseModel):
    text: str


class FolderCreateRequest(BaseModel):
    parent_dir: str | None = None
    name: str


class DeleteRequest(BaseModel):
    path: str


class GitRemoteRequest(BaseModel):
    remote_url: str


class BumpBuildRequest(BaseModel):
    note: str = "推送本地更新至 iPhone"


class ToggleRequest(BaseModel):
    enabled: bool


class WebhookRequest(BaseModel):
    url: str = ""


class TunnelTokenRequest(BaseModel):
    token: str = ""


# ---------- PWA & Host Pages ----------

@app.get("/", response_class=HTMLResponse)
async def serve_pwa_index() -> Response:
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(content=html, headers={"Cache-Control": "no-store, must-revalidate"})


@app.get("/host", response_class=HTMLResponse)
async def serve_host_dashboard(request: Request) -> Response:
    if not is_localhost_request(request):
        raise HTTPException(status_code=403, detail="電腦控制面板僅限本機 (localhost) 開啟")
    html = (WEB_DIR / "host.html").read_text(encoding="utf-8")
    return HTMLResponse(content=html, headers={"Cache-Control": "no-store, must-revalidate"})


@app.get("/manifest.json")
async def serve_manifest() -> FileResponse:
    return FileResponse(
        WEB_DIR / "manifest.json",
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/sw.js")
async def serve_sw() -> FileResponse:
    return FileResponse(
        WEB_DIR / "sw.js",
        media_type="application/javascript",
        headers={"Cache-Control": "no-store, must-revalidate"},
    )


@app.get("/icon-192.png")
async def serve_icon_192() -> FileResponse:
    return FileResponse(WEB_DIR / "icon-192.png", media_type="image/png")


@app.get("/icon-512.png")
async def serve_icon_512() -> FileResponse:
    return FileResponse(WEB_DIR / "icon-512.png", media_type="image/png")


@app.get("/apple-touch-icon.png")
async def serve_apple_icon() -> FileResponse:
    return FileResponse(WEB_DIR / "apple-touch-icon.png", media_type="image/png")


# ---------- Public Version & Auth Endpoints ----------

@app.get("/api/version")
async def api_version() -> dict[str, Any]:
    return config.get_version_info()


@app.get("/api/auth/status")
async def api_auth_status(request: Request) -> dict[str, Any]:
    from .auth import extract_token_from_request, verify_token
    token = extract_token_from_request(request)
    payload = verify_token(token)
    return {
        "authenticated": bool(payload),
        "token": token if payload else None,
        "device_name": config.device_name,
        "pin_length": config.pin_length,
        "version": config.get_version_info(),
        "is_localhost": is_localhost_request(request),
        "interactive_desktop": is_interactive_default_desktop(),
        "desktop_name": get_desktop_name(),
    }


@app.post("/api/auth/login")
async def api_auth_login(body: LoginRequest, request: Request) -> JSONResponse:
    client_ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")
    check_rate_limit(client_ip)

    if not config.verify_pin(body.pin):
        record_failed_attempt(client_ip)
        raise HTTPException(status_code=401, detail="PIN 碼錯誤，請再試一次")

    clear_failed_attempts(client_ip)
    token, ttl = create_token(device_label=body.device_label, remember=body.remember)
    resp = JSONResponse(
        {
            "ok": True,
            "token": token,
            "expires_in": ttl,
            "device_name": config.device_name,
        }
    )
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie(
        key=COOKIE_NAME,
        value=token,
        max_age=ttl,
        httponly=True,
        samesite="lax",
        secure=is_https,
    )
    return resp


@app.post("/api/auth/logout")
async def api_auth_logout() -> JSONResponse:
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(COOKIE_NAME)
    return resp


# ---------- PC Host Localhost-Only Management APIs ----------

@app.get("/api/host/info")
async def api_host_info(request: Request, _: None = Depends(require_localhost)) -> dict[str, Any]:
    ips = await asyncio.to_thread(get_lan_ips)
    primary_ip = ips[0]
    lan_url = f"http://{primary_ip}:{config.port}"
    tunnel = tunnel_manager.get_status()
    active_url = tunnel["public_url"] if tunnel["status"] == "running" and tunnel["public_url"] else lan_url
    wol = await asyncio.to_thread(get_wol_info)
    return {
        "device_name": config.device_name,
        "port": config.port,
        "lan_ips": ips,
        "lan_url": lan_url,
        "active_url": active_url,
        "upload_dir": str(config.upload_dir),
        "initial_pin": config.initial_pin,
        "pin_length": config.pin_length,
        "tunnel": tunnel,
        "connected_devices": list(connected_devices.values()),
        "version": config.get_version_info(),
        "interactive_desktop": is_interactive_default_desktop(),
        "desktop_name": get_desktop_name(),
        "autostart_enabled": is_autostart_enabled(),
        "auto_start_tunnel": config.auto_start_tunnel,
        "notify_webhook_url": config.notify_webhook_url,
        "has_tunnel_token": bool(config.tunnel_token),
        "wol": wol,
    }


@app.get("/api/host/qr")
async def api_host_qr(
    request: Request,
    mode: str = Query("active", pattern="^(active|lan|tunnel)$"),
    _: None = Depends(require_localhost),
) -> Response:
    ips = get_lan_ips()
    lan_url = f"http://{ips[0]}:{config.port}"
    tunnel = tunnel_manager.get_status()
    if mode == "tunnel" and tunnel["public_url"]:
        url = tunnel["public_url"]
    elif mode == "lan":
        url = lan_url
    else:
        url = tunnel["public_url"] if (tunnel["status"] == "running" and tunnel["public_url"]) else lan_url

    qr = qrcode.QRCode(box_size=8, border=2, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0f172a", back_color="#ffffff")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png", headers={"Cache-Control": "no-store"})


@app.post("/api/host/pin")
async def api_host_set_pin(body: PinChangeRequest, _: None = Depends(require_localhost)) -> dict[str, Any]:
    try:
        config.set_pin(body.new_pin, keep_visible_on_host=body.keep_visible_on_host)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"ok": True, "pin_length": config.pin_length, "initial_pin": config.initial_pin}


@app.post("/api/host/upload-dir")
async def api_host_set_upload_dir(body: UploadDirRequest, _: None = Depends(require_localhost)) -> dict[str, Any]:
    try:
        p = config.set_upload_dir(body.path)
        return {"ok": True, "upload_dir": str(p)}
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"無法設定資料夾：{e}")


@app.post("/api/host/open-uploads")
async def api_host_open_uploads(_: None = Depends(require_localhost)) -> dict[str, Any]:
    subprocess.Popen(["explorer", str(config.upload_dir)])
    return {"ok": True, "path": str(config.upload_dir)}


@app.post("/api/host/tunnel/start")
async def api_host_tunnel_start(_: None = Depends(require_localhost)) -> dict[str, Any]:
    return tunnel_manager.start()


@app.post("/api/host/tunnel/stop")
async def api_host_tunnel_stop(_: None = Depends(require_localhost)) -> dict[str, Any]:
    return tunnel_manager.stop()


@app.post("/api/host/autostart")
async def api_host_autostart(body: ToggleRequest, _: None = Depends(require_localhost)) -> dict[str, Any]:
    return set_autostart(body.enabled)


@app.post("/api/host/auto-tunnel")
async def api_host_auto_tunnel(body: ToggleRequest, _: None = Depends(require_localhost)) -> dict[str, Any]:
    config.set_auto_start_tunnel(body.enabled)
    return {"ok": True, "auto_start_tunnel": config.auto_start_tunnel}


@app.post("/api/host/notify-webhook")
async def api_host_notify_webhook(body: WebhookRequest, _: None = Depends(require_localhost)) -> dict[str, Any]:
    config.set_notify_webhook_url(body.url)
    return {"ok": True, "notify_webhook_url": config.notify_webhook_url}


@app.post("/api/host/tunnel-token")
async def api_host_tunnel_token(body: TunnelTokenRequest, _: None = Depends(require_localhost)) -> dict[str, Any]:
    config.set_tunnel_token(body.token)
    return {"ok": True, "has_tunnel_token": bool(config.tunnel_token)}


@app.get("/api/system/wol")
async def api_system_wol(_: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    return get_wol_info()


# ---------- Authenticated Monitoring & Usage APIs ----------

@app.get("/api/system/snapshot")
async def api_system_snapshot(_: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    return {
        "snapshot": monitor.get_snapshot(),
        "history": monitor.get_history(),
        "current_app": usage_tracker.get_current(),
        "tunnel": tunnel_manager.get_status(),
    }


@app.get("/api/system/processes")
async def api_system_processes(
    sort_by: str = Query("memory", pattern="^(memory|cpu)$"),
    limit: int = Query(15, ge=5, le=40),
    _: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    procs = await asyncio.to_thread(monitor.get_top_processes, sort_by, limit)
    return {"processes": procs}


@app.get("/api/usage/daily")
async def api_usage_daily(
    day: str | None = Query(None),
    _: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    return await asyncio.to_thread(usage_tracker.get_daily_report, day)


@app.websocket("/ws/telemetry")
async def ws_telemetry(websocket: WebSocket) -> None:
    payload = verify_websocket_auth(websocket)
    if not payload:
        await websocket.close(code=4401)
        return

    await websocket.accept()
    try:
        # Send initial history bundle
        await websocket.send_json(
            {
                "type": "init",
                "snapshot": monitor.get_snapshot(),
                "history": monitor.get_history(),
                "current_app": usage_tracker.get_current(),
                "version": config.get_version_info(),
            }
        )
        while True:
            await asyncio.sleep(1.5)
            await websocket.send_json(
                {
                    "type": "tick",
                    "snapshot": monitor.get_snapshot(),
                    "current_app": usage_tracker.get_current(),
                }
            )
    except WebSocketDisconnect:
        pass
    except Exception:
        pass


# ---------- Screen Capture & Remote Control APIs ----------

@app.get("/api/screen/monitors")
async def api_screen_monitors(_: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    return {
        "monitors": list_monitors(),
        "interactive_desktop": is_interactive_default_desktop(),
        "desktop_name": get_desktop_name(),
    }


@app.get("/api/screen/capture")
async def api_screen_capture(
    monitor_id: int = Query(1, ge=0, le=10),
    width: int = Query(1280, ge=480, le=1920),
    quality: int = Query(68, ge=30, le=90),
    _: dict[str, Any] = Depends(require_auth),
) -> Response:
    jpeg_bytes = await asyncio.to_thread(capture_screen_jpeg, monitor_id, width, quality)
    return Response(
        content=jpeg_bytes,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )


@app.post("/api/remote/action")
async def api_remote_action(
    body: RemoteActionRequest,
    _: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return execute_remote_action(body.action, steps=body.steps)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/api/clipboard")
async def api_clipboard_get(_: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    text = await asyncio.to_thread(get_pc_clipboard)
    return {"text": text}


@app.post("/api/clipboard")
async def api_clipboard_set(
    body: ClipboardRequest,
    _: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    ok = await asyncio.to_thread(set_pc_clipboard, body.text)
    return {"ok": ok}


# ---------- Bidirectional File / Photo / Video Transfer APIs ----------

@app.get("/api/files/list")
async def api_files_list(
    path: str | None = Query(None),
    sort_by: str = Query("mtime", pattern="^(mtime|name|size)$"),
    _: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    return await asyncio.to_thread(list_directory, path, sort_by)


@app.post("/api/files/upload")
async def api_files_upload(
    files: list[UploadFile] = File(...),
    target_dir: str | None = Form(None),
    _: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    saved = []
    for f in files:
        info = await save_uploaded_file(f, target_dir)
        saved.append(info)
    return {"ok": True, "count": len(saved), "files": saved}


@app.post("/api/files/upload-chunk")
async def api_files_upload_chunk(
    chunk: UploadFile = File(...),
    upload_id: str = Form(...),
    filename: str = Form(...),
    chunk_index: int = Form(...),
    total_chunks: int = Form(...),
    target_dir: str | None = Form(None),
    _: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    return await save_upload_chunk(
        upload=chunk,
        upload_id=upload_id,
        filename=filename,
        chunk_index=chunk_index,
        total_chunks=total_chunks,
        target_dir=target_dir,
    )


@app.get("/api/files/download")
async def api_files_download(
    path: str = Query(...),
    inline: bool = Query(False),
    _: dict[str, Any] = Depends(require_auth),
) -> FileResponse:
    target = resolve_path(path)
    if not target.is_file():
        raise HTTPException(status_code=400, detail="指定路徑不是檔案")
    mime, _ = mimetypes.guess_type(target.name)
    disposition = "inline" if inline else "attachment"
    return FileResponse(
        path=target,
        media_type=mime or "application/octet-stream",
        filename=target.name if not inline else None,
        content_disposition_type=disposition,
    )


@app.get("/api/files/thumb")
async def api_files_thumb(
    path: str = Query(...),
    size: int = Query(360, ge=100, le=800),
    _: dict[str, Any] = Depends(require_auth),
) -> Response:
    data = await asyncio.to_thread(get_or_create_thumbnail, path, size)
    return Response(
        content=data,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=86400"},
    )


@app.post("/api/files/mkdir")
async def api_files_mkdir(
    body: FolderCreateRequest,
    _: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    return create_folder(body.parent_dir, body.name)


@app.post("/api/files/delete")
async def api_files_delete(
    body: DeleteRequest,
    _: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    return delete_path(body.path)


# ---------- Tunnel & Unlimited Update Center APIs (Authenticated) ----------

@app.get("/api/tunnel/status")
async def api_tunnel_status(_: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    return tunnel_manager.get_status()


@app.post("/api/tunnel/start")
async def api_tunnel_start(_: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    return tunnel_manager.start()


@app.post("/api/tunnel/stop")
async def api_tunnel_stop(_: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    return tunnel_manager.stop()


@app.get("/api/updater/status")
async def api_updater_status(_: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    return get_update_status()


@app.post("/api/updater/bump")
async def api_updater_bump(
    body: BumpBuildRequest,
    _: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    ver = bump_local_build(body.note)
    return {"ok": True, "version": ver}


@app.post("/api/updater/git-remote")
async def api_updater_git_remote(
    body: GitRemoteRequest,
    _: dict[str, Any] = Depends(require_auth),
) -> dict[str, Any]:
    try:
        return configure_git_remote(body.remote_url)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.post("/api/updater/pull")
async def api_updater_pull(_: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    return await asyncio.to_thread(pull_git_update)


@app.post("/api/updater/restart")
async def api_updater_restart(_: dict[str, Any] = Depends(require_auth)) -> dict[str, Any]:
    trigger_server_restart()
    return {"ok": True, "message": "伺服器正在重新啟動，請在 3 秒後重新整理"}
