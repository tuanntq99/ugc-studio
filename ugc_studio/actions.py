"""Kho Action & Clip Tái Dùng (2 tầng: mẫu prompt hành động + clip MP4 0s GPU trong chars/*/library/)."""
import json
import os
import re
import subprocess
from pathlib import Path

from . import paths, store

ACTION_KEY_RE = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
ACTION_TYPES = ("action", "library")
ACTION_CATEGORIES = ("handheld", "tabletop", "expression", "product_motion")
ACTION_STATUSES = ("winner", "tested", "new", "review")
VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}
MAX_CLIP_S = 5.0


def _root(root=None) -> Path:
    return Path(root) if root is not None else paths.DATA_ROOT


def _cat_path(root=None) -> Path:
    return _root(root) / "actions" / "catalog.json"


def _default_cat_path() -> Path:
    return Path(paths.RES_ROOT) / "ugc_studio" / "defaults" / "actions" / "catalog.json"


def _key(val, what: str = "hành động") -> str:
    if not isinstance(val, str) or len(val) > 60 or not ACTION_KEY_RE.match(val):
        raise ValueError(f"Mã {what} không hợp lệ (chỉ dùng chữ thường a-z, số 0-9, '-' hoặc '_', tối đa 60 ký tự)")
    return val


def load_catalog(root=None) -> dict:
    p = _cat_path(root)
    if not p.is_file():
        return {"actions": {}, "inserts": {"zoom_in": "chậm từ 100% lên 112%", "pan_up": "lia từ đáy nhãn lên tên sản phẩm"}}
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"actions": {}, "inserts": {}}
    if not isinstance(raw, dict):
        return {"actions": {}, "inserts": {}}
    if not isinstance(raw.get("actions"), dict):
        raw["actions"] = {}
    return raw


def save_catalog(cat: dict, root=None) -> None:
    p = _cat_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.exists():
        store.backup(p)
    store.atomic_write_json(p, cat)


def _infer_category(key: str, item: dict) -> str:
    cat = str(item.get("category") or "").strip().lower()
    if cat in ACTION_CATEGORIES:
        return cat
    if item.get("type") == "library" and "{product}" not in str(item.get("prompt") or ""):
        return "expression"
    if "table" in key or "surface" in str(item.get("prompt") or ""):
        return "tabletop"
    return "handheld"


def validate_action(key: str, data: dict) -> tuple[str, dict]:
    clean_k = _key(key, "hành động")
    if not isinstance(data, dict):
        raise ValueError("Dữ liệu hành động phải là JSON object")
    typ = str(data.get("type") or "action").strip().lower()
    if typ not in ACTION_TYPES:
        raise ValueError(f"Loại hành động chỉ nhận: {', '.join(ACTION_TYPES)}")
    try:
        max_s = round(float(data.get("max_s", 5.0)), 2)
    except (TypeError, ValueError):
        raise ValueError("max_s phải là số từ 1 đến 5")
    if not 1.0 <= max_s <= 5.0:
        raise ValueError("max_s phải nằm trong khoảng 1–5 giây")

    status = str(data.get("status") or "new").strip().lower()
    if status not in ACTION_STATUSES:
        raise ValueError(f"Trạng thái chỉ nhận: {', '.join(ACTION_STATUSES)}")

    prompt = str(data.get("prompt") or "").strip()
    if len(prompt) < 3 or len(prompt) > 400:
        raise ValueError("Mô tả động tác (prompt tiếng Anh) phải dài 3–400 ký tự")

    label = str(data.get("label") or clean_k).strip()[:80]
    cat = str(data.get("category") or _infer_category(clean_k, {"type": typ, "prompt": prompt})).strip().lower()
    if cat not in ACTION_CATEGORIES:
        cat = "handheld"

    raw_tags = data.get("tags") or []
    if not isinstance(raw_tags, list):
        raise ValueError("tags phải là danh sách chuỗi")
    tags = [str(t).strip().lower()[:30] for t in raw_tags if isinstance(t, str) and str(t).strip()][:10]

    clean = {
        "type": typ,
        "max_s": int(max_s) if float(max_s).is_integer() else max_s,
        "status": status,
        "label": label,
        "category": cat,
        "one_shot_ok": bool(data.get("one_shot_ok", True)),
        "tags": tags,
        "prompt": prompt,
    }
    for opt_k in ("keyframe", "sample", "note"):
        if isinstance(data.get(opt_k), str) and data[opt_k].strip():
            clean[opt_k] = data[opt_k].strip()
    return clean_k, clean


def list_action_clips(
    char: str | None = None,
    location: str | None = None,
    product: str | None = None,
    root=None,
) -> list[dict]:
    """Quét toàn bộ clip MP4 có sẵn trong chars/*/library/<loc>/[<product>/]<action>.mp4."""
    r = _root(root)
    croot = r / "chars"
    if not croot.is_dir():
        return []
    out = []
    for cdir in sorted(croot.iterdir()):
        if not cdir.is_dir():
            continue
        cid = cdir.name
        if char and cid != char:
            continue
        lib = cdir / "library"
        if not lib.is_dir():
            continue
        for mp4 in sorted(lib.rglob("*.mp4")):
            if "logs" in mp4.parts:
                continue
            try:
                rel_lib = mp4.relative_to(lib)
            except ValueError:
                continue
            parts = rel_lib.parts
            if len(parts) == 2:
                loc_id, prod_id, shared = parts[0], "", True
            elif len(parts) == 3:
                loc_id, prod_id, shared = parts[0], parts[1], False
            else:
                continue
            if location and loc_id != location:
                continue
            if product and not shared and prod_id != product:
                continue
            st = mp4.stat()
            out.append({
                "rel": mp4.relative_to(r).as_posix(),
                "char": cid,
                "location": loc_id,
                "product": prod_id,
                "shared": shared,
                "action": mp4.stem,
                "size_bytes": int(st.st_size),
                "mtime": int(st.st_mtime),
            })
    out.sort(key=lambda x: (x["action"], not x["shared"], x["char"], x["location"], x["product"]))
    return out


def list_actions(
    category: str | None = None,
    action_type: str | None = None,
    status: str | None = None,
    q: str | None = None,
    char: str | None = None,
    location: str | None = None,
    product: str | None = None,
    root=None,
) -> list[dict]:
    cat_doc = load_catalog(root)
    clips = list_action_clips(char=char, location=location, product=product, root=root)
    by_action: dict[str, list[dict]] = {}
    for cl in clips:
        by_action.setdefault(cl["action"], []).append(cl)

    cat_q = category.strip().lower() if isinstance(category, str) and category.strip() else ""
    typ_q = action_type.strip().lower() if isinstance(action_type, str) and action_type.strip() else ""
    st_q = status.strip().lower() if isinstance(status, str) and status.strip() else ""
    kw_q = q.strip().lower() if isinstance(q, str) and q.strip() else ""

    out = []
    for k, raw in (cat_doc.get("actions") or {}).items():
        if not isinstance(raw, dict):
            continue
        inferred_cat = _infer_category(k, raw)
        act_clips = by_action.get(k, [])
        item = {
            "id": k,
            "type": raw.get("type", "action"),
            "max_s": raw.get("max_s", 5),
            "status": raw.get("status", "new"),
            "label": raw.get("label") or k,
            "category": inferred_cat,
            "one_shot_ok": bool(raw.get("one_shot_ok", True)),
            "tags": list(raw.get("tags") or []),
            "prompt": raw.get("prompt", ""),
            "keyframe": raw.get("keyframe"),
            "sample": raw.get("sample"),
            "note": raw.get("note"),
            "shared": "{product}" not in str(raw.get("prompt") or ""),
            "clips": act_clips,
            "clips_count": len(act_clips),
            "has_clip": len(act_clips) > 0,
        }
        if cat_q and item["category"] != cat_q:
            continue
        if typ_q and item["type"] != typ_q:
            continue
        if st_q and item["status"] != st_q:
            continue
        if kw_q:
            hay = " ".join([k, item["label"], item["prompt"], item["category"], *item["tags"]]).lower()
            if kw_q not in hay:
                continue
        out.append(item)

    rank = {"winner": 0, "tested": 1, "new": 2, "review": 3}
    out.sort(key=lambda x: (not x["has_clip"], rank.get(x["status"], 9), x["id"]))
    return out


def save_action(key: str, data: dict, *, overwrite: bool = True, root=None) -> dict:
    clean_k, clean = validate_action(key, data)
    cat = load_catalog(root)
    if clean_k in cat["actions"] and not overwrite:
        raise FileExistsError(clean_k)
    cat["actions"][clean_k] = clean
    save_catalog(cat, root)
    return {"id": clean_k, **clean}


def delete_action(key: str, root=None) -> bool:
    clean_k = _key(key, "hành động")
    cat = load_catalog(root)
    if clean_k not in cat["actions"]:
        raise ValueError(f"Không tìm thấy hành động '{clean_k}'")
    del cat["actions"][clean_k]
    save_catalog(cat, root)
    return True


def set_action_status(key: str, status: str, root=None) -> dict:
    clean_k = _key(key, "hành động")
    st = str(status or "").strip().lower()
    if st not in ACTION_STATUSES:
        raise ValueError(f"Trạng thái chỉ nhận: {', '.join(ACTION_STATUSES)}")
    cat = load_catalog(root)
    if clean_k not in cat["actions"]:
        raise ValueError(f"Không tìm thấy hành động '{clean_k}'")
    cat["actions"][clean_k]["status"] = st
    save_catalog(cat, root)
    return {"id": clean_k, **cat["actions"][clean_k]}


def restore_defaults(root=None) -> list[str]:
    """Bổ sung các mẫu hành động mặc định còn thiếu (và metadata mới) mà không ghi đè hành động user đã sửa."""
    df = _default_cat_path()
    if not df.is_file():
        return []
    try:
        def_doc = json.loads(df.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    def_acts = def_doc.get("actions") if isinstance(def_doc, dict) else None
    if not isinstance(def_acts, dict):
        return []

    cat = load_catalog(root)
    added = []
    changed = False
    for k, val in def_acts.items():
        if k not in cat["actions"]:
            cat["actions"][k] = val
            added.append(k)
            changed = True
        else:
            # Chi bo sung nhan/nhom neu ban cu thieu, giu nguyen prompt/status/type cua user
            cur = cat["actions"][k]
            for extra in ("label", "category", "one_shot_ok", "tags"):
                if extra not in cur and extra in val:
                    cur[extra] = val[extra]
                    changed = True
    if changed or not _cat_path(root).exists():
        save_catalog(cat, root)
    return added


def _clip_dest(r: Path, char: str, location: str, product: str, action_key: str, shared: bool) -> Path:
    char_id = _key(char, "nhân vật")
    loc_id = _key(location, "bối cảnh")
    act_id = _key(action_key, "hành động")
    if shared:
        return r / "chars" / char_id / "library" / loc_id / f"{act_id}.mp4"
    prod_id = _key(product, "sản phẩm")
    return r / "chars" / char_id / "library" / loc_id / prod_id / f"{act_id}.mp4"


def _transcode_silent_clip(src: Path, dest: Path, *, start: float | None = None, dur: float = MAX_CLIP_S) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y"]
    if start is not None and start > 0:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += [
        "-i", str(src),
        "-t", f"{min(MAX_CLIP_S, max(0.5, float(dur))):.3f}",
        "-an", "-r", "25", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        str(dest),
    ]
    subprocess.run(cmd, check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def promote_shot_to_library(
    vid: str,
    shot_id: str,
    action_key: str,
    *,
    label: str | None = None,
    category: str | None = None,
    shared: bool = False,
    prompt: str | None = None,
    root=None,
) -> dict:
    """Lưu clip của 1 cảnh đã render (clip rời hoặc cắt đoạn từ one_shot.mp4) vào Kho Action để tái sử dụng 0s GPU."""
    r = _root(root)
    clean_k = _key(action_key, "hành động")
    vdir = r / "videos" / str(vid)
    sf = vdir / "shots.json"
    if not sf.is_file():
        raise ValueError(f"Không tìm thấy video '{vid}'")
    shots_doc = json.loads(sf.read_text(encoding="utf-8"))
    char_id = str(shots_doc.get("char") or "")
    loc_id = str(shots_doc.get("location") or "")
    prod_id = str(shots_doc.get("product") or "")
    if not char_id or not loc_id or (not shared and not prod_id):
        raise ValueError("Thiếu thông tin nhân vật / bối cảnh / sản phẩm trong shots.json")

    sdir = vdir / "work" / "shots"
    direct_mp4 = sdir / f"{shot_id}.mp4"
    oneshot_mp4 = sdir / "one_shot.mp4"

    start_s = None
    clip_dur = MAX_CLIP_S
    src_mp4 = None
    if direct_mp4.is_file():
        src_mp4 = direct_mp4
        shot_obj = next((s for s in shots_doc.get("shots", []) if s.get("id") == shot_id), None)
        if shot_obj:
            clip_dur = min(MAX_CLIP_S, float(shot_obj.get("dur") or MAX_CLIP_S))
    elif oneshot_mp4.is_file():
        src_mp4 = oneshot_mp4
        tl_path = vdir / "work" / "timeline.json"
        if tl_path.is_file() and shot_id != "one_shot":
            try:
                tl = json.loads(tl_path.read_text(encoding="utf-8"))
                seg = next((c for c in (tl.get("captions") or []) if c.get("id") == shot_id), None)
                if seg:
                    start_s = float(seg.get("start") or 0.0)
                    clip_dur = min(MAX_CLIP_S, float(seg.get("dur") or MAX_CLIP_S))
            except (OSError, ValueError):
                pass
    if src_mp4 is None:
        raise FileNotFoundError(f"Cảnh '{shot_id}' chưa có file video đã render")

    dest = _clip_dest(r, char_id, loc_id, prod_id, clean_k, shared)
    if dest.exists():
        store.backup(dest)
    _transcode_silent_clip(src_mp4, dest, start=start_s, dur=clip_dur)
    rel_clip = dest.relative_to(r).as_posix()

    cat = load_catalog(r)
    prev = cat["actions"].get(clean_k) if isinstance(cat["actions"].get(clean_k), dict) else {}
    # Quy uoc lib_path trong pipeline/run_video.py: shared=True khong chua "{product}", shared=False co "{product}"
    default_prompt = (
        prev.get("prompt")
        or prompt
        or ("{Sub} performs a natural expressive reaction at the camera." if shared
            else "{Sub} holds the {product} naturally and performs the saved demonstration gesture.")
    )
    if shared and "{product}" in default_prompt:
        default_prompt = default_prompt.replace("{product}", "item")
    if not shared and "{product}" not in default_prompt:
        default_prompt = f"{default_prompt.rstrip('.')} with the {{product}}."

    saved = save_action(
        clean_k,
        {
            "type": "library",
            "max_s": max(2, min(5, round(clip_dur))),
            "status": "tested",
            "label": (label or prev.get("label") or f"Clip {shot_id} ({vid})").strip()[:80],
            "category": category or prev.get("category") or ("expression" if shared else "handheld"),
            "one_shot_ok": True,
            "tags": sorted(set([*(prev.get("tags") or []), "saved", *(["shared"] if shared else [prod_id])]))[:10],
            "keyframe": "free" if shared else (prev.get("keyframe") or "vanity_hold_bottle"),
            "sample": rel_clip,
            "prompt": default_prompt,
        },
        overwrite=True,
        root=r,
    )
    return {"clip_rel": rel_clip, "action": saved}


def import_action_clip(
    char: str,
    location: str,
    action_key: str,
    src_path: str | Path,
    *,
    product: str = "",
    label: str | None = None,
    category: str = "handheld",
    prompt: str | None = None,
    shared: bool = False,
    root=None,
) -> dict:
    """Nạp file video từ máy thành Clip Tái Dùng chuẩn 25fps không tiếng trong chars/<char>/library/."""
    r = _root(root)
    src = Path(src_path)
    if not src.is_file() or src.suffix.lower() not in VIDEO_EXTS:
        raise ValueError("File clip hành động không tồn tại hoặc sai định dạng (.mp4/.mov/.webm/.mkv)")
    clean_k = _key(action_key, "hành động")
    dest = _clip_dest(r, char, location, product, clean_k, shared)
    if dest.exists():
        store.backup(dest)
    _transcode_silent_clip(src, dest, start=0.0, dur=MAX_CLIP_S)
    rel_clip = dest.relative_to(r).as_posix()

    cat = load_catalog(r)
    prev = cat["actions"].get(clean_k) if isinstance(cat["actions"].get(clean_k), dict) else {}
    def_prompt = (
        prompt
        or prev.get("prompt")
        or ("{Sub} performs a reusable expression clip toward the camera." if shared
            else "{Sub} demonstrates the {product} naturally on camera.")
    )
    if shared and "{product}" in def_prompt:
        def_prompt = def_prompt.replace("{product}", "item")
    if not shared and "{product}" not in def_prompt:
        def_prompt = f"{def_prompt.rstrip('.')} with the {{product}}."

    saved = save_action(
        clean_k,
        {
            "type": "library",
            "max_s": 5,
            "status": "tested",
            "label": (label or prev.get("label") or clean_k).strip()[:80],
            "category": category if category in ACTION_CATEGORIES else _infer_category(clean_k, prev),
            "one_shot_ok": True,
            "tags": sorted(set([*(prev.get("tags") or []), "imported", *(["shared"] if shared else [])]))[:10],
            "sample": rel_clip,
            "prompt": def_prompt,
        },
        overwrite=True,
        root=r,
    )
    return {"clip_rel": rel_clip, "action": saved}


def delete_action_clip(rel_path: str, root=None) -> bool:
    r = _root(root).resolve()
    rel = str(rel_path or "").replace("\\", "/").lstrip("/")
    if not rel or ".." in rel or not rel.lower().endswith(".mp4"):
        raise ValueError("Đường dẫn clip không hợp lệ")
    target = (r / rel).resolve()
    try:
        inside = target.relative_to(r).parts
    except ValueError:
        raise ValueError("Đường dẫn clip vượt ngoài thư mục dữ liệu")
    if len(inside) < 4 or inside[0] != "chars" or inside[2] != "library" or "logs" in inside:
        raise ValueError("Chỉ được xóa file .mp4 trong thư mục thư viện hành động (chars/*/library/)")
    if not target.is_file():
        raise FileNotFoundError(rel)
    target.unlink()
    return True
