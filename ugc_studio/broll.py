"""Quản lý clip B-roll cận sản phẩm (không cần người thật) cho từng sản phẩm."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import paths, store

EXTS = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
_WIN_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_SLUG = re.compile(r"^[a-z0-9][a-z0-9_-]{0,48}$")


def probe_video(path: Path) -> dict:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height:format=duration",
             "-of", "json", str(path)],
            capture_output=True, text=True, check=True, timeout=15, creationflags=_WIN_HIDDEN,
        ).stdout
        d = json.loads(out)
        st = (d.get("streams") or [{}])[0]
        dur = float((d.get("format") or {}).get("duration") or 0)
        return {"w": int(st.get("width") or 0), "h": int(st.get("height") or 0), "dur": round(dur, 2)}
    except Exception:
        return {"w": 0, "h": 0, "dur": 0.0}


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9_-]+", "-", (name or "").lower()).strip("-_")
    return (s or "broll")[:40]


def list_broll(prod: dict, data_root: Path | None = None) -> list[dict]:
    root = Path(data_root or paths.DATA_ROOT)
    items = []
    for k, v in (prod.get("broll") or {}).items():
        if not isinstance(v, dict):
            continue
        rel = v.get("video") or ""
        p = root / rel if rel else None
        items.append({
            "slug": k,
            "label": v.get("label") or k,
            "video": rel,
            "dur": v.get("dur") or 0.0,
            "w": v.get("w") or 0,
            "h": v.get("h") or 0,
            "exists": bool(p and p.is_file()),
        })
    return items


def add_broll_clip(
    pid: str,
    src_path: Path,
    *,
    slug: str | None = None,
    label: str = "",
    data_root: Path | None = None,
) -> dict:
    root = Path(data_root or paths.DATA_ROOT)
    src = Path(src_path)
    if not src.is_file() or src.suffix.lower() not in EXTS:
        raise ValueError("Clip B-roll phải là file .mp4/.mov/.webm/.mkv")
    pfile = root / "products" / pid / "product.json"
    if not pfile.is_file():
        raise FileNotFoundError(f"Không thấy sản phẩm {pid}")
    prod = json.loads(pfile.read_text(encoding="utf-8"))
    bmap = prod.setdefault("broll", {})

    base_slug = _slugify(slug or src.stem)
    cand = base_slug
    idx = 2
    while cand in bmap:
        cand = f"{base_slug}-{idx}"
        idx += 1

    bdir = root / "products" / pid / "broll"
    bdir.mkdir(parents=True, exist_ok=True)
    dst = bdir / f"{cand}.mp4"
    if src.suffix.lower() == ".mp4":
        shutil.copy2(src, dst)
    else:
        if str(paths.SCRIPTS) not in sys.path:
            sys.path.insert(0, str(paths.SCRIPTS))
        from video_enc import video_codec_args
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-an",
             *video_codec_args("auto", crf=18), "-movflags", "+faststart", str(dst)],
            check=True, timeout=180, creationflags=_WIN_HIDDEN,
        )

    meta = probe_video(dst)
    rel = dst.relative_to(root).as_posix()
    entry = {"label": (label or src.stem).strip()[:80], "video": rel, **meta}
    bmap[cand] = entry
    store.backup(pfile)
    store.atomic_write_json(pfile, prod)
    return {"slug": cand, **entry, "exists": True}


def delete_broll_clip(pid: str, slug: str, *, data_root: Path | None = None) -> bool:
    if not slug or not _SLUG.fullmatch(slug):
        raise ValueError("Mã clip B-roll không hợp lệ")
    root = Path(data_root or paths.DATA_ROOT)
    pfile = root / "products" / pid / "product.json"
    if not pfile.is_file():
        raise FileNotFoundError(f"Không thấy sản phẩm {pid}")
    prod = json.loads(pfile.read_text(encoding="utf-8"))
    bmap = prod.get("broll")
    if not isinstance(bmap, dict) or slug not in bmap:
        return False
    removed = bmap.pop(slug)
    store.backup(pfile)
    store.atomic_write_json(pfile, prod)
    rel = (removed or {}).get("video") if isinstance(removed, dict) else None
    if rel:
        p = (root / rel).resolve()
        bdir = (root / "products" / pid / "broll").resolve()
        try:
            p.relative_to(bdir)
            if p.is_file():
                p.unlink()
        except ValueError:
            pass
    return True

