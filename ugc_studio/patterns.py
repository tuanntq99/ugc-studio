"""Kho công thức kịch bản (Tầng 2): lưu, kiểm duyệt an toàn policy & định dạng bơm vào prompt Claude."""
import json
import re
from pathlib import Path

from . import paths, store

KEY_RE = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
PACE_HINTS = ("vua", "gon", "sat")
SHOT_TYPES = ("talk", "action", "library")
MOODS = ("hoi", "haohung", "nhonhe", "chot")
MAX_PROMPT_CHARS = 2000

# Chặn các mẫu lời chứng thực giả / cam kết y tế dễ lọt vào từ clip TikTok ngoài đời
FAKE_TESTIMONIAL_PATTERNS = [
    re.compile(r"mình\s+(?:đã\s+)?(?:dùng|xài|uống|bôi|thử)\s+.*?(?:thấy|rất|cực|hẳn)", re.I),
    re.compile(r"(?:dùng|xài)\s+xong\s+(?:mình|em|tôi)\s+thấy", re.I),
    re.compile(r"(?:cam\s+kết|bảo\s+đảm)\s+(?:khỏi|hết|trị)", re.I),
    re.compile(r"(?:điều\s+trị|đặc\s+trị|trị)\s+(?:dứt\s+điểm|tận\s+gốc)", re.I),
]


def _root(root=None) -> Path:
    return Path(root) if root is not None else paths.DATA_ROOT


def _key(val, what: str = "công thức") -> str:
    if not isinstance(val, str) or len(val) > 60 or not KEY_RE.match(val):
        raise ValueError(f"Mã {what} không hợp lệ (chỉ dùng chữ thường a-z, số 0-9, '-' hoặc '_', tối đa 60 ký tự)")
    return val


def _check_safe_text(text: str, field: str) -> None:
    for rx in FAKE_TESTIMONIAL_PATTERNS:
        if rx.search(text):
            raise ValueError(f"Nội dung ở mục '{field}' chứa cụm chứng thực giả / tuyên bố cấm: {text[:80]}")


def _str_list(val, field: str, *, required: bool = False, max_items: int = 12, max_len: int = 240) -> list[str]:
    if val is None:
        items = []
    elif isinstance(val, list):
        items = [str(x).strip() for x in val if isinstance(x, str) and str(x).strip()]
    else:
        raise ValueError(f"Mục '{field}' phải là danh sách chuỗi")
    if required and not items:
        raise ValueError(f"Mục '{field}' không được để trống")
    if len(items) > max_items:
        raise ValueError(f"Mục '{field}' tối đa {max_items} dòng")
    for s in items:
        if len(s) > max_len:
            raise ValueError(f"Mỗi dòng trong '{field}' tối đa {max_len} ký tự")
        _check_safe_text(s, field)
    return items


def validate_pattern(data: dict, *, pid: str | None = None) -> dict:
    if not isinstance(data, dict):
        raise ValueError("Dữ liệu công thức phải là JSON object")
    clean_id = _key(pid if pid is not None else data.get("id"), "công thức")
    name = str(data.get("name") or "").strip()
    if not name or len(name) > 120:
        raise ValueError("Tên công thức phải có và không quá 120 ký tự")
    _check_safe_text(name, "name")

    pace_hint = data.get("pace_hint") or "sat"
    if pace_hint not in PACE_HINTS:
        raise ValueError(f"pace_hint chỉ nhận một trong: {', '.join(PACE_HINTS)}")

    categories = _str_list(data.get("categories") or ["chung"], "categories", required=True, max_items=8, max_len=60)
    hooks = _str_list(data.get("hooks"), "hooks", required=True, max_items=8, max_len=200)
    style_notes = _str_list(data.get("style_notes"), "style_notes", max_items=8, max_len=180)
    avoid = _str_list(data.get("avoid"), "avoid", max_items=8, max_len=160)
    source_refs = _str_list(data.get("source_refs"), "source_refs", max_items=20, max_len=80)

    raw_beats = data.get("beats")
    if not isinstance(raw_beats, list) or not 3 <= len(raw_beats) <= 10:
        raise ValueError("beats phải gồm 3–10 nhịp cảnh")
    beats = []
    for idx, b in enumerate(raw_beats, 1):
        if not isinstance(b, dict):
            raise ValueError(f"Beat #{idx} không hợp lệ")
        role = str(b.get("role") or f"beat_{idx}").strip()
        typ = b.get("type") or "talk"
        if typ not in SHOT_TYPES:
            raise ValueError(f"Beat #{idx}: type chỉ nhận talk, action hoặc library")
        dr = b.get("dur_range") or [2.2, 3.0]
        if not isinstance(dr, (list, tuple)) or len(dr) != 2:
            raise ValueError(f"Beat #{idx}: dur_range phải gồm [min, max]")
        lo, hi = round(float(dr[0]), 2), round(float(dr[1]), 2)
        if lo < 1.0 or hi > 6.0 or lo > hi:
            raise ValueError(f"Beat #{idx}: dur_range phải nằm trong 1,0–6,0 giây")
        mood = b.get("mood") or "nhonhe"
        if mood not in MOODS:
            raise ValueError(f"Beat #{idx}: mood không hợp lệ")
        guide = str(b.get("guide") or "").strip()
        if not guide or len(guide) > 160:
            raise ValueError(f"Beat #{idx}: guide phải có chữ và tối đa 160 ký tự")
        _check_safe_text(guide, f"beats[{idx}].guide")
        beats.append({"role": role[:40], "type": typ, "dur_range": [lo, hi], "mood": mood, "guide": guide})

    clean = {
        "id": clean_id,
        "name": name,
        "categories": categories,
        "pace_hint": pace_hint,
        "hooks": hooks,
        "beats": beats,
        "style_notes": style_notes,
        "avoid": avoid,
        "source_refs": source_refs,
    }
    prompt_txt = format_for_prompt(clean)
    if len(prompt_txt) > MAX_PROMPT_CHARS:
        raise ValueError(f"Công thức quá dài ({len(prompt_txt)} > {MAX_PROMPT_CHARS} ký tự khi nạp prompt)")
    return clean


def format_for_prompt(pat: dict) -> str:
    """Chuyển công thức Tầng 2 thành đoạn hướng dẫn ngắn gọn, luôn đặt dưới luật policy và facts."""
    lines = [
        f"Công thức tham khảo về nhịp & cách mở bài — \"{pat['name']}\" "
        "(CHỈ gợi ý cấu trúc & văn phong; luật policy TikTok Shop, facts, banned_phrases và cấm lời chứng thực giả luôn có ưu tiên CAO HƠN):",
        f"- Nhịp gợi ý: {pat.get('pace_hint', 'sat')}",
        "- Khung hook mở bài (thay slot bằng đúng facts của sản phẩm):",
    ]
    for hk in pat.get("hooks") or []:
        lines.append(f"  * {hk}")
    lines.append("- Chuỗi nhịp cảnh gợi ý:")
    for idx, b in enumerate(pat.get("beats") or [], 1):
        lo, hi = b["dur_range"]
        lines.append(f"  {idx}. [{b['type']} · {lo}-{hi}s · {b['mood']}] ({b['role']}): {b['guide']}")
    if pat.get("style_notes"):
        lines.append("- Văn phong: " + "; ".join(pat["style_notes"]))
    if pat.get("avoid"):
        lines.append("- Tránh: " + "; ".join(pat["avoid"]))
    text = "\n".join(lines)
    if len(text) > MAX_PROMPT_CHARS:
        raise ValueError(f"Đoạn prompt công thức vượt quá {MAX_PROMPT_CHARS} ký tự")
    return text


def list_patterns(category: str | None = None, root=None) -> list[dict]:
    root = _root(root)
    pdir = root / "patterns"
    if not pdir.is_dir():
        return []
    cat_q = category.strip().lower() if isinstance(category, str) and category.strip() else ""
    out = []
    for f in sorted(pdir.glob("*.json")):
        if ".bak." in f.name or not KEY_RE.match(f.stem):
            continue
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
            clean = validate_pattern(raw, pid=f.stem)
        except (OSError, ValueError):
            continue
        cats_low = [c.lower() for c in clean["categories"]]
        match = bool(cat_q and any(cat_q in c or c in cat_q for c in cats_low))
        out.append({**clean, "recommended": match})
    if cat_q:
        out.sort(key=lambda x: (not x["recommended"], x["name"].lower()))
    return out


def get_pattern(pid: str, root=None) -> dict:
    root = _root(root)
    pid = _key(pid, "công thức")
    f = root / "patterns" / f"{pid}.json"
    if not f.is_file():
        raise ValueError(f"Không tìm thấy công thức '{pid}'")
    try:
        raw = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("File công thức bị hỏng JSON")
    return validate_pattern(raw, pid=pid)


def save_pattern(pid: str, data: dict, *, overwrite: bool = True, root=None) -> dict:
    root = _root(root)
    clean = validate_pattern(data, pid=pid)
    target = root / "patterns" / f"{clean['id']}.json"
    if target.exists():
        if not overwrite:
            raise FileExistsError(str(target))
        store.backup(target)
    store.atomic_write_json(target, clean)
    return clean


def delete_pattern(pid: str, root=None) -> bool:
    root = _root(root)
    pid = _key(pid, "công thức")
    target = root / "patterns" / f"{pid}.json"
    if not target.is_file():
        raise ValueError(f"Không tìm thấy công thức '{pid}'")
    store.backup(target)
    target.unlink()
    return True


def restore_defaults(root=None) -> list[str]:
    """Khôi phục các công thức mặc định còn thiếu vào DATA_ROOT/patterns/, không ghi đè bản đã có."""
    import shutil
    dst_dir = _root(root) / "patterns"
    src_dir = Path(paths.RES_ROOT) / "ugc_studio" / "defaults" / "patterns"
    if not src_dir.is_dir():
        return []
    dst_dir.mkdir(parents=True, exist_ok=True)
    restored = []
    for f in sorted(src_dir.glob("*.json")):
        out = dst_dir / f.name
        if out.exists():
            continue
        shutil.copy2(f, out)
        restored.append(f.stem)
    return restored

