from __future__ import annotations

import hashlib
import io
import mimetypes
import os
import re
import string
from pathlib import Path
from typing import Any

import aiofiles
from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps

from .config import DATA_DIR, config

THUMBS_DIR = DATA_DIR / "thumbs"
CHUNKS_DIR = DATA_DIR / "chunks"
THUMBS_DIR.mkdir(parents=True, exist_ok=True)
CHUNKS_DIR.mkdir(parents=True, exist_ok=True)

# Ensure common iPhone / media MIME types are registered on Windows
mimetypes.add_type("video/quicktime", ".mov")
mimetypes.add_type("video/mp4", ".mp4")
mimetypes.add_type("video/mp4", ".m4v")
mimetypes.add_type("image/heic", ".heic")
mimetypes.add_type("image/heif", ".heif")
mimetypes.add_type("image/webp", ".webp")

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic", ".heif", ".tiff"}
PILLOW_THUMB_EXTS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tiff"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi", ".wmv"}
AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg"}
DOC_EXTS = {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt", ".md", ".csv", ".json"}
ARCHIVE_EXTS = {".zip", ".rar", ".7z", ".tar", ".gz"}


def classify_file(path: Path) -> str:
    if path.is_dir():
        return "folder"
    ext = path.suffix.lower()
    if ext in IMAGE_EXTS:
        return "image"
    if ext in VIDEO_EXTS:
        return "video"
    if ext in AUDIO_EXTS:
        return "audio"
    if ext in DOC_EXTS:
        return "document"
    if ext in ARCHIVE_EXTS:
        return "archive"
    return "other"


def sanitize_filename(name: str) -> str:
    name = os.path.basename(name or "file")
    # Strip Windows forbidden chars
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip()
    return cleaned or "unnamed_file"


def get_quick_roots() -> list[dict[str, str]]:
    home = Path.home()
    roots: list[dict[str, str]] = [
        {"id": "uploads", "name": "iPhone 傳入資料夾", "path": str(config.upload_dir), "icon": "inbox"},
    ]
    candidates = [
        ("desktop", "桌面", home / "Desktop", "monitor"),
        ("downloads", "下載", home / "Downloads", "download"),
        ("pictures", "圖片", home / "Pictures", "image"),
        ("videos", "影片", home / "Videos", "video"),
        ("documents", "文件", home / "Documents", "file"),
    ]
    for rid, label, p, icon in candidates:
        if p.exists():
            roots.append({"id": rid, "name": label, "path": str(p), "icon": icon})

    # Available Windows drives
    for letter in string.ascii_uppercase:
        drive = Path(f"{letter}:\\")
        if drive.exists():
            roots.append({"id": f"drive_{letter}", "name": f"磁碟 ({letter}:)", "path": str(drive), "icon": "drive"})
    return roots


def resolve_path(path_str: str | None) -> Path:
    if not path_str or not path_str.strip():
        return config.upload_dir
    try:
        p = Path(path_str).expanduser().resolve()
    except Exception:
        raise HTTPException(status_code=400, detail="無效的檔案路徑")
    if not p.exists():
        raise HTTPException(status_code=404, detail="找不到指定的路徑或檔案")
    return p


def list_directory(path_str: str | None = None, sort_by: str = "mtime") -> dict[str, Any]:
    target = resolve_path(path_str)
    if not target.is_dir():
        raise HTTPException(status_code=400, detail="指定路徑不是資料夾")

    items: list[dict[str, Any]] = []
    try:
        with os.scandir(target) as it:
            for entry in it:
                try:
                    # Skip system/hidden dotfiles if inaccessible
                    stat = entry.stat(follow_symlinks=False)
                    p = Path(entry.path)
                    cat = classify_file(p)
                    items.append(
                        {
                            "name": entry.name,
                            "path": str(p),
                            "is_dir": entry.is_dir(follow_symlinks=False),
                            "category": cat,
                            "size": 0 if entry.is_dir(follow_symlinks=False) else stat.st_size,
                            "mtime": int(stat.st_mtime),
                            "can_thumb": (not entry.is_dir(follow_symlinks=False)) and (p.suffix.lower() in PILLOW_THUMB_EXTS),
                            "mime": mimetypes.guess_type(entry.name)[0] or "application/octet-stream",
                        }
                    )
                except (PermissionError, OSError):
                    continue
    except PermissionError:
        raise HTTPException(status_code=403, detail="沒有存取此資料夾的權限")

    # Folders first, then files sorted by mtime desc (or name/size)
    if sort_by == "name":
        items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
    elif sort_by == "size":
        items.sort(key=lambda x: (not x["is_dir"], -x["size"], x["name"].lower()))
    else:
        items.sort(key=lambda x: (not x["is_dir"], -x["mtime"], x["name"].lower()))

    parent = str(target.parent) if target.parent != target else None
    return {
        "path": str(target),
        "parent": parent,
        "roots": get_quick_roots(),
        "items": items[:500],
        "total_count": len(items),
    }


def make_unique_path(directory: Path, filename: str) -> Path:
    safe_name = sanitize_filename(filename)
    candidate = directory / safe_name
    if not candidate.exists():
        return candidate
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 1
    while True:
        candidate = directory / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


async def save_uploaded_file(upload: UploadFile, target_dir: str | None = None) -> dict[str, Any]:
    dest_dir = resolve_path(target_dir) if target_dir else config.upload_dir
    if not dest_dir.is_dir():
        dest_dir = config.upload_dir

    dest_path = make_unique_path(dest_dir, upload.filename or "upload.bin")
    total_bytes = 0
    chunk_size = 1024 * 1024  # 1 MB streaming chunks (supports large 4K videos cleanly)

    try:
        async with aiofiles.open(dest_path, "wb") as f:
            while True:
                chunk = await upload.read(chunk_size)
                if not chunk:
                    break
                await f.write(chunk)
                total_bytes += len(chunk)
    except Exception as e:
        if dest_path.exists():
            try:
                dest_path.unlink()
            except OSError:
                pass
        raise HTTPException(status_code=500, detail=f"寫入檔案失敗：{e}")
    finally:
        await upload.close()

    return {
        "name": dest_path.name,
        "path": str(dest_path),
        "size": total_bytes,
        "category": classify_file(dest_path),
    }


async def save_upload_chunk(
    upload: UploadFile,
    upload_id: str,
    filename: str,
    chunk_index: int,
    total_chunks: int,
    target_dir: str | None = None,
) -> dict[str, Any]:
    safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", upload_id)[:64]
    if not safe_id:
        raise HTTPException(status_code=400, detail="無效的上傳識別碼")

    part_file = CHUNKS_DIR / f"{safe_id}.part"
    mode = "wb" if chunk_index == 0 else "ab"
    chunk_size = 1024 * 1024

    try:
        async with aiofiles.open(part_file, mode) as f:
            while True:
                data = await upload.read(chunk_size)
                if not data:
                    break
                await f.write(data)
    finally:
        await upload.close()

    if chunk_index + 1 >= total_chunks:
        dest_dir = resolve_path(target_dir) if target_dir else config.upload_dir
        if not dest_dir.is_dir():
            dest_dir = config.upload_dir
        dest_path = make_unique_path(dest_dir, filename)
        import shutil
        shutil.move(str(part_file), str(dest_path))
        size = dest_path.stat().st_size
        return {
            "completed": True,
            "file": {
                "name": dest_path.name,
                "path": str(dest_path),
                "size": size,
                "category": classify_file(dest_path),
            },
        }

    return {"completed": False, "chunk_index": chunk_index, "total_chunks": total_chunks}


def get_or_create_thumbnail(path_str: str, max_size: int = 360) -> bytes:
    target = resolve_path(path_str)
    if not target.is_file() or target.suffix.lower() not in PILLOW_THUMB_EXTS:
        raise HTTPException(status_code=404, detail="不支援產生此檔案的縮圖")

    stat = target.stat()
    cache_key = hashlib.sha1(f"{target}|{stat.st_mtime_ns}|{stat.st_size}|{max_size}".encode()).hexdigest()
    thumb_path = THUMBS_DIR / f"{cache_key}.jpg"
    if thumb_path.exists():
        return thumb_path.read_bytes()

    try:
        with Image.open(target) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=78, optimize=True)
            data = buf.getvalue()
            thumb_path.write_bytes(data)
            return data
    except Exception:
        raise HTTPException(status_code=500, detail="無法讀取或縮放圖片")


def create_folder(parent_dir: str | None, name: str) -> dict[str, Any]:
    parent = resolve_path(parent_dir)
    safe = sanitize_filename(name)
    new_dir = parent / safe
    new_dir.mkdir(parents=True, exist_ok=True)
    return {"name": new_dir.name, "path": str(new_dir)}


def delete_path(path_str: str) -> dict[str, Any]:
    target = resolve_path(path_str)
    if target.is_dir():
        try:
            target.rmdir()  # Only delete empty folders for safety
        except OSError:
            raise HTTPException(status_code=400, detail="為了安全，僅允許刪除空資料夾")
    else:
        target.unlink()
    return {"ok": True, "deleted": str(target)}
