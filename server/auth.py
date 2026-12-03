from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from collections import defaultdict
from typing import Any

from fastapi import HTTPException, Request, WebSocket, status

from .config import config

COOKIE_NAME = "auralink_session"
SESSION_TTL_REMEMBER = 60 * 60 * 24 * 30  # 30 days
SESSION_TTL_SHORT = 60 * 60 * 12          # 12 hours

# Simple in-memory rate limiter for PIN attempts: ip -> list of failed timestamps
_failed_attempts: dict[str, list[float]] = defaultdict(list)
_MAX_ATTEMPTS = 8
_LOCKOUT_WINDOW = 300  # 5 minutes

# Track active authenticated devices (in-memory)
connected_devices: dict[str, dict[str, Any]] = {}


def is_localhost_request(request: Request) -> bool:
    client_host = request.client.host if request.client else ""
    # Reject if proxied via Cloudflare Tunnel (CF-Connecting-IP or X-Forwarded-For present)
    if request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for"):
        return False
    return client_host in ("127.0.0.1", "::1", "localhost")


def _sign(payload_b64: str) -> str:
    return hmac.new(
        config.secret_key.encode("utf-8"),
        payload_b64.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def create_token(device_label: str = "iPhone", remember: bool = True) -> tuple[str, int]:
    ttl = SESSION_TTL_REMEMBER if remember else SESSION_TTL_SHORT
    now = int(time.time())
    payload = {
        "sub": device_label[:64],
        "iat": now,
        "exp": now + ttl,
        "v": config._data.get("pin_salt", "")[:8],  # Invalidate old sessions if PIN changes
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    b64 = base64.urlsafe_b64encode(raw).decode("ascii")
    sig = _sign(b64)
    return f"{b64}.{sig}", ttl


def verify_token(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    try:
        b64, sig = token.split(".", 1)
        expected = _sign(b64)
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(base64.urlsafe_b64decode(b64.encode("ascii")))
        if payload.get("exp", 0) < int(time.time()):
            return None
        if payload.get("v") != config._data.get("pin_salt", "")[:8]:
            return None
        return payload
    except Exception:
        return None


def check_rate_limit(client_ip: str) -> None:
    now = time.time()
    recent = [t for t in _failed_attempts[client_ip] if now - t < _LOCKOUT_WINDOW]
    _failed_attempts[client_ip] = recent
    if len(recent) >= _MAX_ATTEMPTS:
        wait = int(_LOCKOUT_WINDOW - (now - recent[0]))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"PIN 碼嘗試次數過多，請在 {wait} 秒後再試",
        )


def record_failed_attempt(client_ip: str) -> None:
    _failed_attempts[client_ip].append(time.time())


def clear_failed_attempts(client_ip: str) -> None:
    _failed_attempts.pop(client_ip, None)


def extract_token_from_request(request: Request) -> str | None:
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    cookie_token = request.cookies.get(COOKIE_NAME)
    if cookie_token:
        return cookie_token
    query_token = request.query_params.get("token")
    if query_token:
        return query_token
    return None


def require_auth(request: Request) -> dict[str, Any]:
    token = extract_token_from_request(request)
    payload = verify_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="尚未登入或登入已過期，請輸入 PIN 碼",
        )
    ip = request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")
    ua = request.headers.get("user-agent", "")
    connected_devices[ip] = {
        "ip": ip,
        "label": payload.get("sub", "裝置"),
        "via_tunnel": bool(request.headers.get("cf-connecting-ip")),
        "last_seen": int(time.time()),
        "user_agent": ua[:120],
    }
    return payload


def require_localhost(request: Request) -> None:
    if not is_localhost_request(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="此功能僅限在電腦本機控制面板操作",
        )


def verify_websocket_auth(websocket: WebSocket) -> dict[str, Any] | None:
    token = websocket.query_params.get("token") or websocket.cookies.get(COOKIE_NAME)
    return verify_token(token)
