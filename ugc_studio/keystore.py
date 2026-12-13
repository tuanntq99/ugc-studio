"""API key Anthropic cho chế độ "API key": mã hóa Windows DPAPI, kiểm key qua /v1/models (spec Đợt 5 §3.1–3.2).

Key chỉ nằm trong file `claude_key.dpapi`; chỉ tài khoản Windows đã lưu mới giải mã được. Không ghi key vào nhật ký.
"""
from __future__ import annotations

import ctypes
import os
import re
import urllib.error
import urllib.request
from http.client import HTTPException   # tham số `http` của verify che tên module, nên nhập thẳng lớp
from pathlib import Path

from . import paths

KEY_RE = re.compile(r"^sk-ant-[A-Za-z0-9_-]{20,}$")
ENTROPY = b"ugc-studio/anthropic"
MODELS_URL = "https://api.anthropic.com/v1/models?limit=1"
VERIFY_TIMEOUT = 15
_UI_FORBIDDEN = 0x1


def key_path() -> Path:
    return paths.APP_ROOT / "claude_key.dpapi"


def normalize(key) -> str | None:
    if not isinstance(key, str):
        return None
    k = key.strip()
    return k if KEY_RE.match(k) else None


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def _dpapi(protect: bool, data: bytes) -> bytes:
    if os.name != "nt":
        raise OSError("DPAPI chỉ có trên Windows")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    inp, _b1 = _blob(data)
    ent, _b2 = _blob(ENTROPY)
    out = _Blob()
    if not fn(ctypes.byref(inp), None, ctypes.byref(ent), None, None, _UI_FORBIDDEN, ctypes.byref(out)):
        raise OSError(ctypes.get_last_error(), "DPAPI lỗi")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.memset(out.pbData, 0, out.cbData)   # không để bản rõ nằm lại trong vùng nhớ DPAPI cấp
        ctypes.windll.kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def save(key: str) -> None:
    k = normalize(key)
    if k is None:
        raise ValueError("API key sai dạng")
    data = _dpapi(True, k.encode("utf-8"))
    p = key_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, p)


def load() -> str | None:
    try:
        return normalize(_dpapi(False, key_path().read_bytes()).decode("utf-8"))
    except (OSError, ValueError):
        return None


def clear() -> bool:
    try:
        key_path().unlink()
        return True
    except FileNotFoundError:
        return False


def hint(key: str) -> str:
    return "…" + key[-4:]


def _http(url: str, headers: dict, timeout: float) -> int:
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code


def verify(key: str, *, http=_http) -> str:
    """"ok" | "invalid" | "rate_limit" | "network". Chỉ gửi key tới api.anthropic.com."""
    k = normalize(key)
    if k is None:
        return "invalid"
    try:
        code = http(MODELS_URL, {"x-api-key": k, "anthropic-version": "2023-06-01"}, VERIFY_TIMEOUT)
    except (OSError, HTTPException, ValueError):   # phản hồi hỏng (proxy, captive portal) = lỗi mạng
        return "network"
    if code == 200:
        return "ok"
    if code in (401, 403):
        return "invalid"
    if code == 429:
        return "rate_limit"
    return "network"
