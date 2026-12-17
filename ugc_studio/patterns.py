"""Kho công thức kịch bản (Tầng 2): lưu, kiểm duyệt an toàn policy & định dạng bơm vào prompt Claude."""
import json
import re
from pathlib import Path

from . import paths, store

KEY_RE = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
PACE_HINTS = ("vua", "gon", "sat")
SHOT_TYPES = ("talk", "action", "library")
MOODS = ("hoi", "haohung", "nhonhe", "chot")
PLATFORMS = ("tiktok", "shopee", "shorts")
FRAMEWORKS = ("pas", "skeptic", "stress_test", "us_vs_them", "comment_reply", "three_reasons", "unboxing_deal", "custom")
STATUSES = ("winner", "tested", "draft")
SHOT_MODE_HINTS = ("one_shot", "multi_cut")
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

    raw_plats = data.get("platforms")
    if isinstance(raw_plats, list):
        platforms = [str(p).strip().lower() for p in raw_plats if isinstance(p, str) and str(p).strip().lower() in PLATFORMS]
    else:
        platforms = []
    if not platforms:
        platforms = ["tiktok"]

    framework = str(data.get("framework") or "custom").strip().lower()
    if framework not in FRAMEWORKS:
        framework = "custom"

    status = str(data.get("status") or "tested").strip().lower()
    if status not in STATUSES:
        status = "tested"

    shot_mode_hint = str(data.get("shot_mode_hint") or "one_shot").strip().lower()
    if shot_mode_hint not in SHOT_MODE_HINTS:
        shot_mode_hint = "one_shot"

    cta_note = str(data.get("cta_note") or "").strip()[:160]
    if cta_note:
        _check_safe_text(cta_note, "cta_note")

    clean = {
        "id": clean_id,
        "name": name,
        "categories": categories,
        "platforms": list(dict.fromkeys(platforms)),
        "framework": framework,
        "status": status,
        "shot_mode_hint": shot_mode_hint,
        "pace_hint": pace_hint,
        "hooks": hooks,
        "beats": beats,
        "cta_note": cta_note,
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
    if pat.get("cta_note"):
        lines.append(f"- CTA gợi ý: {pat['cta_note']}")
    if pat.get("style_notes"):
        lines.append("- Văn phong: " + "; ".join(pat["style_notes"]))
    if pat.get("avoid"):
        lines.append("- Tránh: " + "; ".join(pat["avoid"]))
    text = "\n".join(lines)
    if len(text) > MAX_PROMPT_CHARS:
        raise ValueError(f"Đoạn prompt công thức vượt quá {MAX_PROMPT_CHARS} ký tự")
    return text


def list_patterns(
    category: str | None = None,
    *,
    platform: str | None = None,
    status: str | None = None,
    q: str | None = None,
    root=None,
) -> list[dict]:
    root = _root(root)
    pdir = root / "patterns"
    if not pdir.is_dir():
        return []
    cat_q = category.strip().lower() if isinstance(category, str) and category.strip() else ""
    plat_q = platform.strip().lower() if isinstance(platform, str) and platform.strip() else ""
    st_q = status.strip().lower() if isinstance(status, str) and status.strip() else ""
    kw_q = q.strip().lower() if isinstance(q, str) and q.strip() else ""
    out = []
    for f in sorted(pdir.glob("*.json")):
        if ".bak." in f.name or not KEY_RE.match(f.stem):
            continue
        try:
            raw = json.loads(f.read_text(encoding="utf-8"))
            clean = validate_pattern(raw, pid=f.stem)
        except (OSError, ValueError):
            continue
        if plat_q and plat_q not in (clean.get("platforms") or []):
            continue
        if st_q and clean.get("status") != st_q:
            continue
        cats_low = [c.lower() for c in clean["categories"]]
        if kw_q:
            hay = " ".join([clean["name"], clean["id"], clean.get("framework", ""), *cats_low, *(clean.get("hooks") or [])]).lower()
            if kw_q not in hay:
                continue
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


def _safe_snippet(text: str, fallback: str) -> str:
    txt = str(text or "").strip()[:140]
    if not txt:
        return fallback
    try:
        _check_safe_text(txt, "extract")
        return txt
    except ValueError:
        return fallback


def extract_pattern_from_video(
    vid: str,
    pid: str,
    name: str,
    *,
    platforms: list[str] | None = None,
    framework: str = "custom",
    root=None,
) -> dict:
    """Rút công thức kịch bản tái sử dụng từ video đã làm (`videos/<vid>/shots.json`)."""
    root = _root(root)
    sf = root / "videos" / str(vid) / "shots.json"
    if not sf.is_file():
        raise ValueError(f"Không tìm thấy kịch bản của video '{vid}'")
    try:
        shots_doc = json.loads(sf.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError(f"File shots.json của video '{vid}' bị hỏng")
    raw_shots = shots_doc.get("shots") if isinstance(shots_doc, dict) else None
    if not isinstance(raw_shots, list) or len(raw_shots) < 3:
        raise ValueError("Video cần có ít nhất 3 cảnh để rút thành công thức")

    # Đọc ngành hàng sản phẩm nếu có trên đĩa
    cats = ["chung"]
    prod_id = shots_doc.get("product")
    if isinstance(prod_id, str) and prod_id:
        pf = root / "products" / prod_id / "product.json"
        if pf.is_file():
            try:
                cat = str(json.loads(pf.read_text(encoding="utf-8")).get("category") or "").strip()
                if cat:
                    cats = [cat, "chung"]
            except (OSError, ValueError):
                pass

    sliced = raw_shots[:10]
    beats = []
    for idx, s in enumerate(sliced):
        typ = s.get("type") if s.get("type") in SHOT_TYPES else "action"
        dur = float(s.get("dur") or 2.8)
        lo = max(1.0, round(dur - 0.4, 1))
        hi = min(6.0, max(lo, round(dur + 0.4, 1)))
        mood = s.get("mood") if s.get("mood") in MOODS else ("hoi" if idx == 0 else "chot" if idx == len(sliced) - 1 else "nhonhe")
        role = "hook" if idx == 0 else ("cta" if idx == len(sliced) - 1 else f"beat_{idx + 1}")
        raw_txt = s.get("note") or s.get("line") or s.get("vo") or s.get("action") or f"Cảnh {idx + 1}"
        guide = _safe_snippet(raw_txt, f"Triển khai nhịp {role} bám sát facts của sản phẩm")
        beats.append({"role": role, "type": typ, "dur_range": [lo, hi], "mood": mood, "guide": guide})

    first_line = sliced[0].get("line") or sliced[0].get("vo") or ""
    hook_txt = _safe_snippet(first_line, "Mở đầu bằng câu hỏi hoặc điểm nổi bật từ facts của [tên sản phẩm].")
    opts = shots_doc.get("render_opts") if isinstance(shots_doc.get("render_opts"), dict) else {}
    shot_mode = opts.get("shot_mode") if opts.get("shot_mode") in SHOT_MODE_HINTS else "one_shot"
    last_cta = _safe_snippet(sliced[-1].get("line") or sliced[-1].get("vo") or "", "Mời bấm giỏ hàng góc trái xem chi tiết")

    data = {
        "id": pid,
        "name": name,
        "categories": cats,
        "platforms": platforms or ["tiktok"],
        "framework": framework if framework in FRAMEWORKS else "custom",
        "status": "tested",
        "shot_mode_hint": shot_mode,
        "pace_hint": shots_doc.get("pace") if shots_doc.get("pace") in PACE_HINTS else "sat",
        "hooks": [hook_txt],
        "beats": beats,
        "cta_note": last_cta,
        "style_notes": [f"Rút nhịp từ video mẫu {vid}"],
        "avoid": ["Không sao chép cứng tên thương hiệu cũ hoặc lời chứng thực cá nhân"],
        "source_refs": [f"video:{vid}"],
    }
    return save_pattern(pid, data, overwrite=True, root=root)


