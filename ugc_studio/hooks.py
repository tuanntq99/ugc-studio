"""Kho Hook Bank (câu mở 3 giây đầu) tách riêng khỏi `patterns/` tại DATA_ROOT/hooks/hooks.json."""
import json
from pathlib import Path

from . import paths, patterns, store

HOOK_TYPES = ("pain", "skeptic", "spec_number", "comment_reply", "mistake", "deal_unbox", "custom")
HOOK_STATUSES = ("winner", "tested", "untested")


def _root(root=None) -> Path:
    return Path(root) if root is not None else paths.DATA_ROOT


def _hooks_file(root=None) -> Path:
    return _root(root) / "hooks" / "hooks.json"


def _default_file() -> Path:
    return Path(paths.RES_ROOT) / "ugc_studio" / "defaults" / "hooks" / "hooks.json"


def validate_hook(data: dict, *, hid: str | None = None) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Dữ liệu hook phải là JSON object")
    clean_id = patterns._key(hid if hid is not None else data.get("id"), "hook")
    text = str(data.get("text") or "").strip()
    if len(text) < 6 or len(text) > 200:
        raise ValueError("Câu hook phải dài từ 6 đến 200 ký tự")
    patterns._check_safe_text(text, "text")

    hook_type = str(data.get("hook_type") or "custom").strip().lower()
    if hook_type not in HOOK_TYPES:
        raise ValueError(f"hook_type chỉ nhận một trong: {', '.join(HOOK_TYPES)}")

    raw_plats = data.get("platforms")
    plats = [str(p).strip().lower() for p in (raw_plats or []) if isinstance(p, str) and str(p).strip().lower() in patterns.PLATFORMS]
    if not plats:
        plats = ["tiktok"]

    cats = patterns._str_list(data.get("categories") or ["chung"], "categories", required=True, max_items=8, max_len=60)
    status = str(data.get("status") or "tested").strip().lower()
    if status not in HOOK_STATUSES:
        raise ValueError(f"status chỉ nhận một trong: {', '.join(HOOK_STATUSES)}")

    visual_cue = str(data.get("visual_cue") or "").strip()[:160]
    if visual_cue:
        patterns._check_safe_text(visual_cue, "visual_cue")
    source_note = str(data.get("source_note") or "").strip()[:120]

    return {
        "id": clean_id,
        "text": text,
        "hook_type": hook_type,
        "platforms": list(dict.fromkeys(plats)),
        "categories": cats,
        "status": status,
        "visual_cue": visual_cue,
        "source_note": source_note,
    }


def _read_all(root=None) -> list[dict]:
    f = _hooks_file(root)
    if not f.is_file():
        return []
    try:
        raw = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = raw.get("hooks") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    out, seen = [], set()
    for it in items:
        if not isinstance(it, dict):
            continue
        try:
            c = validate_hook(it)
        except ValueError:
            continue
        if c["id"] not in seen:
            seen.add(c["id"])
            out.append(c)
    return out


def _write_all(items: list[dict], root=None) -> None:
    target = _hooks_file(root)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        store.backup(target)
    store.atomic_write_json(target, {"hooks": items})


def list_hooks(
    platform: str | None = None,
    category: str | None = None,
    hook_type: str | None = None,
    status: str | None = None,
    q: str | None = None,
    root=None,
) -> list[dict]:
    items = _read_all(root)
    plat_q = platform.strip().lower() if isinstance(platform, str) and platform.strip() else ""
    cat_q = category.strip().lower() if isinstance(category, str) and category.strip() else ""
    type_q = hook_type.strip().lower() if isinstance(hook_type, str) and hook_type.strip() else ""
    st_q = status.strip().lower() if isinstance(status, str) and status.strip() else ""
    kw_q = q.strip().lower() if isinstance(q, str) and q.strip() else ""

    out = []
    for hk in items:
        if plat_q and plat_q not in hk["platforms"]:
            continue
        if type_q and hk["hook_type"] != type_q:
            continue
        if st_q and hk["status"] != st_q:
            continue
        cats_low = [c.lower() for c in hk["categories"]]
        if kw_q:
            hay = " ".join([hk["text"], hk["id"], hk["visual_cue"], *cats_low]).lower()
            if kw_q not in hay:
                continue
        match = bool(cat_q and any(cat_q in c or c in cat_q for c in cats_low))
        out.append({**hk, "recommended": match})

    rank = {"winner": 0, "tested": 1, "untested": 2}
    out.sort(key=lambda x: (not x["recommended"], rank.get(x["status"], 9), x["id"]))
    return out


def save_hook(hid: str, data: dict, *, overwrite: bool = True, root=None) -> dict:
    clean = validate_hook(data, hid=hid)
    items = _read_all(root)
    idx = next((i for i, x in enumerate(items) if x["id"] == clean["id"]), -1)
    if idx >= 0:
        if not overwrite:
            raise FileExistsError(clean["id"])
        items[idx] = clean
    else:
        items.append(clean)
    _write_all(items, root)
    return clean


def delete_hook(hid: str, root=None) -> bool:
    clean_id = patterns._key(hid, "hook")
    items = _read_all(root)
    nxt = [x for x in items if x["id"] != clean_id]
    if len(nxt) == len(items):
        raise ValueError(f"Không tìm thấy hook '{clean_id}'")
    _write_all(nxt, root)
    return True


def set_hook_status(hid: str, status: str, root=None) -> dict:
    clean_id = patterns._key(hid, "hook")
    st = str(status or "").strip().lower()
    if st not in HOOK_STATUSES:
        raise ValueError(f"status chỉ nhận một trong: {', '.join(HOOK_STATUSES)}")
    items = _read_all(root)
    for idx, x in enumerate(items):
        if x["id"] == clean_id:
            items[idx] = {**x, "status": st}
            _write_all(items, root)
            return items[idx]
    raise ValueError(f"Không tìm thấy hook '{clean_id}'")


def restore_defaults(root=None) -> list[str]:
    """Bổ sung các hook mặc định còn thiếu vào DATA_ROOT/hooks/hooks.json, giữ nguyên hook user đã sửa."""
    df = _default_file()
    if not df.is_file():
        return []
    try:
        raw = json.loads(df.read_text(encoding="utf-8")).get("hooks") or []
    except (OSError, ValueError):
        return []
    cur = _read_all(root)
    have = {x["id"] for x in cur}
    added = []
    for it in raw:
        try:
            c = validate_hook(it)
        except ValueError:
            continue
        if c["id"] not in have:
            cur.append(c)
            have.add(c["id"])
            added.append(c["id"])
    if added or not _hooks_file(root).exists():
        _write_all(cur, root)
    return added
