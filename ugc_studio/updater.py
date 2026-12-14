"""Kiểm tra và cài bản mới của exe từ GitHub Releases của repo công khai.

Chỉ hỏi api.github.com của đúng repo, chỉ tải asset có đường dẫn trong
github.com/<repo>/releases/download/, kiểm SHA-256 theo file .sha256 đi kèm rồi mới thay exe.
Windows cho đổi tên exe đang chạy: exe cũ đổi thành .old (xóa ở lần mở sau), bản mới vào đúng tên cũ.
"""
import hashlib
import json
import os
import re
import urllib.request
from pathlib import Path

from ._version import __version__ as VERSION

REPO = "tuanntq99/ugc-studio"
LATEST_URL = f"https://api.github.com/repos/{REPO}/releases/latest"
ASSET_PREFIX = f"https://github.com/{REPO}/releases/download/"
EXE_ASSET = "UGC.Studio.exe"
SHA_ASSET = "UGC-Studio.exe.sha256"
MAX_BYTES = 80 * 1024 * 1024


class UpdateError(Exception):
    pass


def parse(v) -> tuple | None:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(v or "").strip())
    return tuple(int(x) for x in m.groups()) if m else None


def _fetch(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "UGC-Studio-updater",
                                               "Accept": "application/octet-stream, application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise UpdateError("File tải về quá lớn")
    return data


def _latest(fetch) -> dict:
    try:
        rel = json.loads(fetch(LATEST_URL))
    except UpdateError:
        raise
    except Exception as e:
        raise UpdateError(f"Không hỏi được GitHub: {e}") from e
    if not isinstance(rel, dict) or not parse(rel.get("tag_name")):
        raise UpdateError("GitHub trả về bản phát hành không hợp lệ")
    return rel


def check(fetch=_fetch) -> dict:
    rel = _latest(fetch)
    latest, cur = parse(rel["tag_name"]), parse(VERSION)
    return {"current": VERSION, "latest": ".".join(map(str, latest)),
            "newer": bool(cur and latest > cur), "notes_url": rel.get("html_url") or ""}


def _asset(rel: dict, name: str) -> str:
    for a in rel.get("assets") or []:
        if isinstance(a, dict) and a.get("name") == name:
            url = str(a.get("browser_download_url") or "")
            if not url.startswith(ASSET_PREFIX):
                raise UpdateError(f"Đường dẫn tải {name} không thuộc repo {REPO}")
            return url
    raise UpdateError(f"Bản phát hành thiếu {name}")


def install(exe, fetch=_fetch) -> dict:
    """Tải bản mới nhất, kiểm SHA-256, thay `exe`. -> {"version"}. Lỗi thì exe cũ giữ nguyên."""
    exe = Path(exe)
    rel = _latest(fetch)
    latest, cur = parse(rel["tag_name"]), parse(VERSION)
    if not cur or latest <= cur:
        raise UpdateError("Đang dùng bản mới nhất")
    exe_url, sha_url = _asset(rel, EXE_ASSET), _asset(rel, SHA_ASSET)
    want = fetch(sha_url).decode("ascii", "replace").split()
    want = want[0].lower() if want else ""
    data = fetch(exe_url)
    if not re.fullmatch(r"[0-9a-f]{64}", want) or hashlib.sha256(data).hexdigest() != want:
        raise UpdateError("SHA-256 của file tải về không khớp, chưa cài")
    new, old = exe.with_name(exe.name + ".new"), exe.with_name(exe.name + ".old")
    new.write_bytes(data)
    try:
        if old.exists():
            old.unlink()
        os.replace(exe, old)
    except OSError as e:
        new.unlink(missing_ok=True)
        raise UpdateError(f"Không thay được exe: {e}") from e
    try:
        os.replace(new, exe)
    except OSError as e:
        os.replace(old, exe)          # trả exe cũ về chỗ
        new.unlink(missing_ok=True)
        raise UpdateError(f"Không thay được exe: {e}") from e
    return {"version": ".".join(map(str, latest))}


def cleanup_old(exe) -> None:
    """Xóa exe cũ (.old) còn lại từ lần cập nhật trước; bỏ qua nếu chưa xóa được."""
    try:
        Path(str(exe) + ".old").unlink(missing_ok=True)
    except OSError:
        pass
