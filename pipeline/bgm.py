"""Danh sách và đường dẫn nhạc nền BGM (CC0 mặc định + nhạc người dùng thêm trong DATA_ROOT/bgm)."""
from __future__ import annotations

from pathlib import Path

EXTS = {".ogg", ".mp3", ".wav", ".m4a"}
BUILTIN_LABELS = {
    "upbeat_clean": "Tươi sáng · Review gọn",
    "warm_lofi": "Ấm áp · Skincare / Mỹ phẩm",
    "tech_minimal": "Hiện đại · Đồ công nghệ",
}


def bgm_dir(data_root: str | Path) -> Path:
    return Path(data_root) / "bgm"


def list_bgm(data_root: str | Path) -> list[dict]:
    d = bgm_dir(data_root)
    if not d.is_dir():
        return []
    out = []
    for p in sorted(d.iterdir()):
        if not p.is_file() or p.suffix.lower() not in EXTS:
            continue
        stem = p.stem
        out.append({
            "id": stem,
            "name": BUILTIN_LABELS.get(stem, stem.replace("-", " ").replace("_", " ").strip()),
            "file": p.name,
            "builtin": stem in BUILTIN_LABELS,
        })
    return out


def resolve_bgm(bgm_id: str | None, data_root: str | Path) -> Path | None:
    if not bgm_id or not isinstance(bgm_id, str):
        return None
    clean = bgm_id.strip()
    if not clean or "/" in clean or "\\" in clean or ".." in clean:
        return None
    d = bgm_dir(data_root)
    if not d.is_dir():
        return None
    for p in sorted(d.iterdir()):
        if p.is_file() and p.suffix.lower() in EXTS and (p.stem == clean or p.name == clean):
            return p
    return None

