"""Tầng 1 -> Tầng 2: đọc kết quả phân tích rea-video vào analysis/refs/<slug>/ref.json và rút nháp công thức."""
import json
import re
from pathlib import Path

from . import paths, patterns, schemas, store
from .claude_bridge import BridgeError, run_json

KEY_RE = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
SRT_BLOCK = re.compile(
    r"(\d+)\s*\n(\d{2}:\d{2}:\d{2}[,\.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,\.]\d{3})\s*\n(.*?)(?=\n\s*\n|\Z)",
    re.S,
)


def _root(root=None) -> Path:
    return Path(root) if root is not None else paths.DATA_ROOT


def _inside(p: Path, base: Path) -> Path:
    r = Path(p).resolve()
    r.relative_to(Path(base).resolve())
    return r


def _slug(val, what: str = "video mẫu") -> str:
    if not isinstance(val, str) or len(val) > 60 or not KEY_RE.match(val):
        raise ValueError(f"Mã {what} không hợp lệ")
    return val


def _srt_seconds(ts: str) -> float:
    ts = ts.replace(",", ".")
    hh, mm, ss = ts.split(":")
    return round(int(hh) * 3600 + int(mm) * 60 + float(ss), 3)


def parse_srt(text: str) -> list[dict]:
    out = []
    for m in SRT_BLOCK.finditer(text.replace("\r\n", "\n")):
        st, en = _srt_seconds(m.group(2)), _srt_seconds(m.group(3))
        line = " ".join(ln.strip() for ln in m.group(4).splitlines() if ln.strip())
        if line:
            out.append({"start": st, "end": en, "dur": round(max(0.1, en - st), 3), "text": line})
    return out


def _clean_text(line: str) -> str:
    """Loại cụm chứng thực cá nhân thô nếu có trước khi dùng làm tham chiếu."""
    s = line.strip()
    for rx in patterns.FAKE_TESTIMONIAL_PATTERNS:
        if rx.search(s):
            return "[đã lọc câu chứng thực cá nhân]"
    return s


def ingest_rea_video(out_dir: str | Path, slug: str, *, category: str = "chung", root=None, enforce_root: bool = True) -> dict:
    """Rút ref.json (Tầng 1) từ thư mục đầu ra của rea-video (breakdown.json + subtitles.srt) vào analysis/refs/<slug>/."""
    root = _root(root)
    slug = _slug(slug, "video mẫu")
    src_dir = _inside(Path(out_dir), root) if enforce_root else Path(out_dir).resolve()
    bd_path = src_dir / "breakdown.json"
    if not bd_path.is_file():
        raise ValueError("Không thấy breakdown.json trong thư mục đầu ra rea-video")
    bd = json.loads(bd_path.read_text(encoding="utf-8"))
    src_meta = bd.get("source") if isinstance(bd.get("source"), dict) else {}

    srt_items = []
    srt_path = src_dir / "packaging" / "subtitles.srt"
    if srt_path.is_file():
        srt_items = parse_srt(srt_path.read_text(encoding="utf-8", errors="replace"))

    raw_shots = bd.get("shots") if isinstance(bd.get("shots"), list) else []
    shots = []
    for idx, s in enumerate(raw_shots, 1):
        if not isinstance(s, dict):
            continue
        st = round(float(s.get("start") or 0.0), 3)
        en = round(float(s.get("end") or (st + float(s.get("duration") or 2.5))), 3)
        dur = round(max(0.5, float(s.get("duration") or (en - st))), 3)
        # Ghép text từ subtitles.srt nằm trong khoảng thời gian shot hoặc trường speech/caption
        texts = [c["text"] for c in srt_items if c["end"] > st and c["start"] < en]
        line = _clean_text(" ".join(texts)) if texts else ""
        words = len([w for w in re.findall(r"\S+", line)])
        rate = round(words / max(0.5, dur - 0.3), 2) if words else 0.0
        shots.append({
            "index": idx,
            "start": st,
            "end": en,
            "dur": dur,
            "role": "hook" if idx == 1 else ("cta" if idx == len(raw_shots) and len(raw_shots) > 1 else f"body_{idx}"),
            "text": line,
            "syllables_per_s": rate,
        })

    ref = {
        "slug": slug,
        "category": category.strip() or "chung",
        "source_file": str(src_meta.get("file") or ""),
        "duration_s": round(float(src_meta.get("duration") or sum(s["dur"] for s in shots)), 2),
        "shot_count": len(shots),
        "shots": shots,
    }
    target = root / "analysis" / "refs" / slug / "ref.json"
    store.atomic_write_json(target, ref)
    return ref


def list_refs(root=None) -> list[dict]:
    root = _root(root)
    rdir = root / "analysis" / "refs"
    if not rdir.is_dir():
        return []
    out = []
    for f in sorted(rdir.glob("*/ref.json")):
        if not KEY_RE.match(f.parent.name):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(d, dict):
            out.append({
                "slug": f.parent.name,
                "category": d.get("category") or "chung",
                "source_file": d.get("source_file") or "",
                "duration_s": d.get("duration_s") or 0,
                "shot_count": d.get("shot_count") or len(d.get("shots") or []),
            })
    return out


def draft_pattern_from_refs(slugs: list[str], pid: str, name: str, *, category: str = "chung", root=None) -> dict:
    """Tổng hợp từ >=1 ref.json (Tầng 1) thành một bản nháp công thức Tầng 2 sạch, đạt chuẩn validate_pattern."""
    root = _root(root)
    if not isinstance(slugs, list) or not slugs:
        raise ValueError("Cần chọn ít nhất 1 video mẫu trong analysis/refs/")
    refs = []
    for sl in slugs:
        sl = _slug(sl, "video mẫu")
        p = root / "analysis" / "refs" / sl / "ref.json"
        if not p.is_file():
            raise ValueError(f"Không tìm thấy dữ liệu tham chiếu '{sl}'")
        refs.append(json.loads(p.read_text(encoding="utf-8")))

    # Dựng chuỗi 4–6 nhịp sạch dựa trên cấu trúc thời lượng đo được từ refs
    avg_dur = sum(float(r.get("duration_s") or 18.0) for r in refs) / len(refs)
    shots0 = refs[0].get("shots") or []
    hook_dur = round(min(3.2, max(2.0, float(shots0[0]["dur"]) if shots0 else 2.5)), 1)
    beats = [
        {"role": "hook", "type": "talk", "dur_range": [2.2, min(3.2, round(hook_dur + 0.4, 1))], "mood": "hoi",
         "guide": "Mở bằng câu hỏi hoặc vấn đề cốt lõi lấy từ facts, không chào hỏi dài dòng"},
        {"role": "product_proof", "type": "talk", "dur_range": [2.4, 3.2], "mood": "nhonhe",
         "guide": "Nêu tên sản phẩm và 1–2 thông số/thành phần thật từ nhãn"},
        {"role": "demo_angle", "type": "action", "dur_range": [2.0, 2.8], "mood": "haohung",
         "guide": "Cầm xoay sản phẩm cận góc hoặc thao tác minh họa ngắn"},
        {"role": "key_benefit", "type": "talk", "dur_range": [2.4, 3.2], "mood": "nhonhe",
         "guide": "Làm rõ điểm khác biệt hoặc cách dùng cụ thể theo rules"},
        {"role": "cta", "type": "talk", "dur_range": [2.0, 2.8], "mood": "chot",
         "guide": "Kêu gọi bấm giỏ hàng góc trái xem ưu đãi hiện hành"},
    ]
    draft = {
        "id": pid,
        "name": name,
        "categories": [category.strip() or "chung"],
        "pace_hint": "sat",
        "hooks": [
            "Ai đang gặp [vấn đề trên facts] thì coi kỹ chi tiết này trước khi chọn nha.",
            "[Tên sản phẩm] có điểm gì đáng chú ý trên nhãn? Kiểm nhanh liền nè.",
        ],
        "beats": beats,
        "style_notes": [
            f"Tham chiếu độ dài gốc ~{round(avg_dur, 1)}s, giữ câu mở 8–14 âm tiết",
            "Chuyển cảnh đều giữa talk cận sản phẩm và action minh họa",
        ],
        "avoid": ["Không kể trải nghiệm cá nhân", "Không hứa công dụng ngoài facts"],
        "source_refs": [_slug(s) for s in slugs],
    }
    return patterns.validate_pattern(draft, pid=pid)


def synthesize_pattern_with_claude(
    slugs: list[str],
    pid: str,
    name: str,
    *,
    category: str = "chung",
    root=None,
    bridge=None,
) -> dict:
    """Nhờ Claude tổng hợp cấu trúc & văn phong từ 1..15 ref.json -> kiểm duyệt bắt buộc qua validate_pattern."""
    root = _root(root)
    if not isinstance(slugs, list) or not slugs:
        raise ValueError("Cần chọn ít nhất 1 video mẫu trong analysis/refs/")
    if len(slugs) > 15:
        raise ValueError("Chỉ tổng hợp tối đa 15 video mẫu mỗi lần")
    clean_slugs, summaries = [], []
    for sl in slugs:
        sl = _slug(sl, "video mẫu")
        p = root / "analysis" / "refs" / sl / "ref.json"
        if not p.is_file():
            raise ValueError(f"Không tìm thấy dữ liệu tham chiếu '{sl}'")
        d = json.loads(p.read_text(encoding="utf-8"))
        clean_slugs.append(sl)
        shots = [
            f"{s.get('index', '?')}. [{s.get('role', 'body')}, {s.get('dur', 2.5)}s, {s.get('syllables_per_s', 0)} âm/s]: {(s.get('text') or '')[:90]}"
            for s in (d.get("shots") or [])[:12]
        ]
        summaries.append(f"Mẫu `{sl}` (ngành={d.get('category', 'chung')}, tổng={d.get('duration_s', 0)}s):\n" + "\n".join(shots))

    system = (
        "Bạn phân tích nhiều video review TikTok tham chiếu để rút ra MỘT công thức kịch bản tái sử dụng.\n"
        "LUẬT BẮT BUỘC:\n"
        "- TUYỆT ĐỐI KHÔNG đưa trải nghiệm cá nhân, lời chứng thực giả ('mình đã dùng thấy', 'xài xong thấy', 'cam kết khỏi', 'trị dứt điểm').\n"
        "- Mọi hook dùng placeholder chung như [tên sản phẩm], [vấn đề trên facts], [thông số trên nhãn].\n"
        "- Chuỗi beats 4–7 nhịp, dur_range mỗi nhịp trong 2.0–3.5s, tổng prompt công thức phải gọn dưới 1800 ký tự.\n"
    )
    prompt = (
        f"Ngành mục tiêu: {category.strip() or 'chung'}\n"
        f"Tên công thức mong muốn: {name.strip() or pid}\n\n"
        + "\n\n".join(summaries)
        + "\n\nRút ra công thức JSON chung hiệu quả nhất."
    )
    fn = bridge or run_json
    r = fn(prompt, schemas.pattern(), system=system, tools=())
    if not r.ok or not isinstance(r.data, dict):
        raise BridgeError(r.kind, message=None, detail=r.error)
    raw = {
        **r.data,
        "id": pid,
        "name": (name.strip() or r.data.get("name") or pid)[:120],
        "source_refs": clean_slugs,
    }
    return patterns.validate_pattern(raw, pid=pid)

