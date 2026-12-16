"""Kiểm video theo policy TikTok Shop "nội dung quảng cáo không liên quan" (phần 3).

Lớp F (phần này): cắt khung từ mp4 theo work/timeline.json, nhờ Claude so với ảnh sản phẩm thật.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import unicodedata
from pathlib import Path

from .claude_bridge import BridgeError

PROMPTS = Path(__file__).parent / "prompts"
FRAME_POS = (0.2, 0.5, 0.8)


class PolicyError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind
        self.message = message


NO_TIMELINE_MSG = "Thiếu work/timeline.json — render lại video để kiểm khung hình"


def read_timeline(vdir: Path) -> list[dict]:
    """[{"id","type","start","dur"}] từ work/timeline.json do run_video.py ghi."""
    p = Path(vdir) / "work" / "timeline.json"
    try:
        shots = json.loads(p.read_text(encoding="utf-8"))["shots"]
        return [{"id": str(s["id"]), "type": str(s.get("type", "")), "start": float(s["start"]),
                 "dur": float(s["dur"])} for s in shots]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise PolicyError("no_timeline", NO_TIMELINE_MSG) from e


def frame_times(timeline: list[dict]) -> list[tuple[str, int, float]]:
    return [(s["id"], n, s["start"] + s["dur"] * f)
            for s in timeline for n, f in enumerate(FRAME_POS, start=1)]


def extract_frames(mp4: Path, timeline: list[dict], out_dir: Path, ffmpeg: str = "ffmpeg") -> list[dict]:
    """Cắt 3 khung/cảnh ra out_dir (xóa thư mục cũ trước). -> [{"shot","n","path"}]."""
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    frames = []
    for sid, n, t in frame_times(timeline):
        dst = out_dir / f"{sid}_{n}.png"
        subprocess.run([ffmpeg, "-v", "error", "-ss", f"{t:.3f}", "-i", str(mp4), "-frames:v", "1", "-y", str(dst)],
                       check=True, capture_output=True, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        frames.append({"shot": sid, "n": n, "path": dst})
    return frames


def main_sku(product: dict) -> str | None:
    skus = product.get("skus") or {}
    return next(iter(skus), None)


def real_refs(product: dict, data_root: Path) -> list[Path]:
    """Ảnh thật để so: ảnh SKU chính + ảnh cận nhãn (refs.label_closeup). Bỏ file không tồn tại."""
    rels = []
    sku = main_sku(product)
    if sku:
        rels.append((product["skus"][sku] or {}).get("ref"))
    rels.append(((product.get("refs") or {}).get("label_closeup") or {}).get("image"))
    out = []
    for r in rels:
        if r:
            p = Path(data_root) / r
            if p.is_file() and p not in out:
                out.append(p)
    return out


FRAMES_SCHEMA = {
    "type": "object",
    "required": ["shots"],
    "additionalProperties": False,
    "properties": {"shots": {"type": "array", "items": {
        "type": "object",
        "required": ["id", "product_visible", "clear", "label_match", "other_products", "reason", "worst_frame"],
        "additionalProperties": False,
        "properties": {
            "id": {"type": "string"},
            "product_visible": {"type": "string", "enum": ["co", "khong", "mot_phan"]},
            "clear": {"type": "boolean"},
            "label_match": {"type": "string", "enum": ["khop", "sai", "khong_doc_duoc"]},
            "other_products": {"type": "boolean"},
            "reason": {"type": "string"},
            "worst_frame": {"type": "integer", "minimum": 1, "maximum": 3},
        }}}},
}


def frames_prompt(timeline: list[dict], frames: list[dict], product: dict, refs: list[Path], policy_text: str) -> str:
    by_shot: dict[str, list[str]] = {}
    for f in frames:
        by_shot.setdefault(f["shot"], []).append(str(Path(f["path"]).resolve()))
    lines = [f"Sản phẩm: {product.get('name', '')}",
             f"Mô tả bao bì: {product.get('look', '')}",
             "Ảnh sản phẩm thật (đọc bằng Read trước khi chấm):"]
    lines += [f"- {p.resolve()}" for p in refs] or ["- (không có)"]
    lines += ["", "Các cảnh của video (mỗi cảnh 3 khung ở 20%/50%/80% thời lượng):"]
    for s in timeline:
        lines.append(f"- id={s['id']} loại={s['type']} từ {s['start']:.1f}s dài {s['dur']:.1f}s")
        lines += [f"    khung {i}: {p}" for i, p in enumerate(by_shot.get(s["id"], []), start=1)]
    lines += ["", "Trả về đúng một mục cho mỗi id cảnh ở trên.", "", "--- Toàn văn policy ---", policy_text]
    return "\n".join(lines)


def run_frame_check(vdir: Path, product: dict, policy_text: str, bridge, data_root: Path,
                    frames_dir: Path | None = None, reuse_frames: bool = False) -> dict:
    """Cắt khung (trừ khi reuse_frames) rồi gọi Claude một lần cho cả video. -> {"shots":[…], "frames":[…]}.

    frames_dir mặc định videos/<vid>/policy/frames; spike truyền thư mục tạm để không ghi vào videos/."""
    vdir = Path(vdir)
    timeline = read_timeline(vdir)
    out = Path(frames_dir) if frames_dir else vdir / "policy" / "frames"
    if reuse_frames:
        frames = [{"shot": s, "n": n, "path": out / f"{s}_{n}.png"} for s, n, _ in frame_times(timeline)]
    else:
        frames = extract_frames(vdir / f"{vdir.name}.mp4", timeline, out)
    refs = real_refs(product, data_root)
    system = (PROMPTS / "policy_frames.md").read_text(encoding="utf-8")
    dirs = [out.resolve()] + sorted({p.parent.resolve() for p in refs})
    r = bridge(frames_prompt(timeline, frames, product, refs, policy_text), FRAMES_SCHEMA,
               system=system, tools=["Read"], add_dirs=dirs,
               max_turns=len(frames) + len(refs) + 6)   # mỗi ảnh một lần Read, mặc định 8 lượt không đủ
    if not r.ok:
        raise BridgeError(r.kind)
    return {"shots": r.data.get("shots", []), "frames": frames, "seconds": r.seconds}



# ---- Lớp S: luật kịch bản (thuần) ----

STOP = {"va", "cua", "cho", "voi", "la", "co", "duoc", "the", "nay", "mot"}
CTA_PHRASES = ("gio hang", "bam link", "bam vao link", "mua ngay", "chot don", "dat hang", "dat ngay", "inbox")
MIN_FACTS = 2
MIN_INSERT_S = 3.0
MIN_SHARE = 0.5
CTA_FREE_S = 3.0
_DIGITS = ["khong", "mot", "hai", "ba", "bon", "nam", "sau", "bay", "tam", "chin"]


def norm(s: str) -> str:
    """Chữ thường, bỏ dấu, đ→d, chỉ giữ chữ và số (các từ cách nhau một dấu cách)."""
    s = unicodedata.normalize("NFD", (s or "").lower().replace("đ", "d"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def say_number(n: int) -> str:
    """Cách đọc số < 1000 đã bỏ dấu: 120 -> "mot tram hai muoi"."""
    if n == 0:
        return _DIGITS[0]
    h, t, u = n // 100, n // 10 % 10, n % 10
    out = []
    if h:
        out += [_DIGITS[h], "tram"]
    if t == 1:
        out.append("muoi")
    elif t > 1:
        out += [_DIGITS[t], "muoi"]
    elif h and u:
        out.append("linh")
    if u:
        out.append("lam" if u == 5 and t >= 1 else _DIGITS[u])
    return " ".join(out)


def _content_words(text: str) -> list[str]:
    words = []
    for w in norm(text).split():
        if w.isdigit() and int(w) < 1000:
            words += say_number(int(w)).split()
        else:
            words.append(w)
    return [w for w in words if len(w) >= 2 and w not in STOP]


def fact_mentioned(fact: str, text: str) -> bool:
    """Fact được nói khi ≥ 60% từ nội dung của nó có trong text."""
    need = set(_content_words(fact))
    if not need:
        return False
    have = set(norm(text).split()) | set(_content_words(text))   # caption/lời có thể viết số bằng chữ số
    return len(need & have) * 10 >= len(need) * 6


def _item(code, level, msg, shot=None, frame=None, hint=None, **extra) -> dict:
    return {"code": code, "level": level, "msg": msg, "shot": shot, "frame": frame, "hint": hint, **extra}


def _spoken(shot: dict) -> str:
    return " ".join(str(shot.get(k) or "") for k in ("line", "vo")).strip()


def _has_phrase(text: str, phrases) -> bool:
    n = f" {norm(text)} "
    return any(f" {p} " in n for p in phrases)


_GIFT_SPLIT = re.compile(r"\bqua tang\b|\btang kem\b|\btang\b|\bkem\b|\bcombo\b")


def gift_phrases(text: str) -> list[str]:
    """Cụm tên sản phẩm trong một dòng khuyến mãi/quà tặng, đã norm, bỏ số lượng và phần trong ngoặc.
    "Quà tặng sữa dưỡng thể 50g (độc quyền…)" -> ["sua duong the"]. Chỉ giữ cụm ≥ 2 từ để tránh khớp nhầm."""
    raw = re.sub(r"\([^)]*\)", " ", text)
    out = []
    for seg in (s for part in re.split(r"[+,;.]", raw) for s in _GIFT_SPLIT.split(norm(part))):
        words = [w for w in seg.split() if not any(c.isdigit() for c in w) and w not in ("hop", "chai", "lo", "tuyp")]
        if len(words) >= 2:
            out.append(" ".join(words))
    return out

def script_items(shots: dict, product: dict, caption: str | None, product_poses: set[str] | None = None) -> list[dict]:
    """S1–S6 và S8 (S7 do API gộp từ validate). caption None thì không có S6."""
    sl = [s for s in (shots.get("shots") or []) if isinstance(s, dict)]
    refs = product.get("refs") or {}
    items: list[dict] = []

    # S1
    spoken = " ".join(_spoken(s) for s in sl)
    facts = (product.get("facts") or {}).get("items") or []
    n = sum(1 for f in facts if fact_mentioned(str(f), spoken))
    items.append(_item("S1", "ok" if n >= MIN_FACTS else "error",
                       f"Policy: kịch bản nói {n} thông tin từ nhãn" + ("." if n >= MIN_FACTS else f", cần ít nhất {MIN_FACTS} (S1)."),
                       hint=None if n >= MIN_FACTS else "Thêm thông tin cụ thể từ nhãn (thành phần, công dụng, quy cách) vào lời thoại."))

    # S2
    t, bad, any_cta = 0.0, None, False
    for i, s in enumerate(sl):
        if _has_phrase(_spoken(s), CTA_PHRASES):
            any_cta = True
            if bad is None and (i == 0 or t < CTA_FREE_S):
                bad = s.get("id")
        t += float(s.get("dur") or 0)
    if bad is not None:
        items.append(_item("S2", "error", f"Policy: cảnh {bad} kêu gọi mua quá sớm, chỉ được kêu gọi sau 3 giây đầu và không ở cảnh đầu (S2).",
                           shot=bad, hint="Chuyển câu kêu gọi mua xuống cảnh cuối."))
    elif not any_cta:
        items.append(_item("S2", "warn", "Policy: video chưa có câu kêu gọi mua (S2).", hint="Nên thêm một câu kêu gọi ở cảnh cuối."))
    else:
        items.append(_item("S2", "ok", "Policy: kêu gọi mua nằm sau phần giới thiệu."))

    def has_product(s: dict) -> bool:
        if s.get("type") in ("insert", "broll"):
            return True
        kf = s.get("keyframe")
        if kf:
            if product_poses is not None:
                return kf in product_poses
            return kf != "free"
        return s.get("type") == "library" and product_poses is None

    def _has_real_ref(p: dict) -> bool:
        ms = main_sku(p)
        if ms and (p.get("skus", {}).get(ms) or {}).get("ref"):
            return True
        return bool(refs)

    def _valid_prod_shot(s: dict) -> bool:
        t = s.get("type")
        if t == "insert":
            return s.get("ref") in refs
        if t == "broll":
            br = product.get("broll") or {}
            sk = product.get("skus") or {}
            if s.get("broll"):
                return s.get("broll") in br
            return bool((s.get("sku") in sk) or main_sku(product))
        return has_product(s)

    # S3
    prod_shots = [s for s in sl if has_product(s) and _valid_prod_shot(s)]
    if not _has_real_ref(product):
        items.append(_item("S3", "error", "Policy: sản phẩm chưa có ảnh thật để đối chiếu (S3).",
                           hint="Thêm ảnh SKU thật vào sản phẩm."))
    elif not prod_shots:
        items.append(_item("S3", "error", "Policy: kịch bản chưa có cảnh hiển thị sản phẩm (S3).",
                           hint="Chọn tư thế nhân vật cầm sản phẩm ở ít nhất một cảnh."))
    else:
        items.append(_item("S3", "ok", f"Policy: có {len(prod_shots)} cảnh hiển thị sản phẩm."))

    # S4
    prod_s = sum(float(s.get("dur") or 0) for s in sl if has_product(s))
    total = sum(float(s.get("dur") or 0) for s in sl)
    if prod_s + 1e-9 < MIN_INSERT_S:
        items.append(_item("S4", "error", f"Policy: sản phẩm chỉ xuất hiện {prod_s:.1f} giây, cần ít nhất {MIN_INSERT_S:.1f} giây (S4).",
                           hint="Tăng thời lượng hoặc thêm cảnh nhân vật cầm sản phẩm."))
    elif total and prod_s < MIN_SHARE * total - 1e-9:
        items.append(_item("S4", "warn", f"Policy: sản phẩm xuất hiện {prod_s:.1f}/{total:.1f} giây, dưới một nửa video, F1 có thể không đạt (S4).",
                           hint="Dùng thêm tư thế nhân vật cầm sản phẩm để sản phẩm xuất hiện trên nửa video."))
    else:
        items.append(_item("S4", "ok", f"Policy: sản phẩm xuất hiện {prod_s:.1f} giây."))

    # S5
    kinds = {(s.get("type"), s.get("keyframe") or s.get("ref") or s.get("broll") or s.get("sku")) for s in sl if has_product(s)}
    if len(kinds) >= 2:
        items.append(_item("S5", "ok", f"Policy: sản phẩm xuất hiện ở {len(kinds)} góc khác nhau."))
    else:
        items.append(_item("S5", "warn", "Policy: sản phẩm chỉ xuất hiện ở một góc, nên có thêm cảnh khác (S5).",
                           hint="Thêm cảnh insert hoặc cảnh nhân vật cầm sản phẩm ở góc khác."))

    # S6
    if caption is not None:
        miss = []
        if norm(product.get("name", "")) not in norm(caption):
            miss.append("tên sản phẩm")
        if not any(fact_mentioned(str(f), caption) for f in facts):
            miss.append("một thông tin từ nhãn")
        disc = product.get("disclaimer")
        if disc and norm(disc) not in norm(caption):
            miss.append("câu cảnh báo")
        if miss:
            items.append(_item("S6", "error", f"Policy: caption thiếu {', '.join(miss)} (S6).", hint="Sửa caption cho đủ tên, thông tin và cảnh báo."))
        else:
            items.append(_item("S6", "ok", "Policy: caption có tên, thông tin và cảnh báo."))

    # S8
    skus = product.get("skus") or {}
    names = []
    for key in list(skus)[1:]:
        sku = skus[key] or {}
        # tên/noun một từ dễ trùng sản phẩm chính ("kem") → chỉ dùng cụm ≥ 2 từ và không nằm trong tên sản phẩm chính
        main_name = f" {norm(str(product.get('name') or ''))} "
        terms = [x for x in (norm(str(sku[k])) for k in ("noun", "name") if sku.get(k))
                 if len(x.split()) >= 2 and f" {x} " not in main_name] + gift_phrases(str(sku.get("note") or ""))
        if _has_phrase(spoken, [t_ for t_ in terms if t_]):
            names.append(str(sku.get("name") or key))
    for p in (product.get("promo") or {}).get("items") or []:
        if fact_mentioned(str(p), spoken) or _has_phrase(spoken, gift_phrases(str(p))):
            names.append(str(p))
    if names:
        items.append(_item("S8", "warn", f"Policy: lời thoại nhắc sản phẩm phụ hoặc quà tặng ({', '.join(names)}), cần có link hoặc ghi rõ là quà tặng (S8).",
                           hint="Tick ô M4 khi đã gắn link hoặc ghi rõ trong caption.", names=names))
    else:
        items.append(_item("S8", "ok", "Policy: không nhắc sản phẩm phụ."))
    return items


def needs_m4(items: list[dict]) -> list[str]:
    """Tên SKU phụ / quà tặng mà S8 bắt được (rỗng thì không cần ô M4)."""
    return [n for i in items if i.get("code") == "S8" and i.get("level") != "ok" for n in i.get("names") or []]


# ---- Lớp F: gộp kết quả Claude (thuần) ----

def frame_items(result: dict, timeline: list[dict], frames_rel: dict, has_refs: bool) -> list[dict]:
    """F1–F4. Cảnh Claude không trả coi như không thấy sản phẩm; id lạ bị bỏ qua."""
    known = {s["id"] for s in timeline}
    got = {str(r.get("id")): r for r in (result.get("shots") or []) if isinstance(r, dict) and str(r.get("id")) in known}
    total = sum(s["dur"] for s in timeline)

    def frame_of(sid):
        wf = got[sid].get("worst_frame")
        return frames_rel.get((sid, wf)) if isinstance(wf, int) else None

    def seen(sid):
        r = got.get(sid)
        return bool(r) and r.get("product_visible") in ("co", "mot_phan")

    items: list[dict] = []
    clear = sum(s["dur"] for s in timeline if got.get(s["id"], {}).get("product_visible") == "co" and got[s["id"]].get("clear"))
    share = clear / total if total else 0.0
    if share + 1e-9 >= MIN_SHARE:
        items.append(_item("F1", "ok", f"Sản phẩm rõ ở {share:.0%} thời lượng video."))
    else:
        items.append(_item("F1", "error", f"Sản phẩm chỉ rõ ở {share:.0%} thời lượng, cần ít nhất {MIN_SHARE:.0%} (F1).",
                           hint="Tăng cảnh insert ảnh thật hoặc chọn cảnh thấy rõ sản phẩm."))

    if not has_refs:
        items.append(_item("F2", "error", "Không có ảnh sản phẩm thật để so (F2).", hint="Thêm ảnh sản phẩm thật vào sản phẩm."))
    else:
        wrong = [s["id"] for s in timeline if got.get(s["id"], {}).get("label_match") == "sai"]
        for sid in wrong:
            items.append(_item("F2", "error", f"Cảnh {sid}: sai mẫu hoặc nhãn so với ảnh thật. {got[sid].get('reason', '')}".strip(),
                               shot=sid, frame=frame_of(sid), hint=f"Tạo lại khung đầu cho cảnh {sid} hoặc đổi sang tư thế khác rõ sản phẩm hơn."))
        if not wrong:
            items.append(_item("F2", "ok", "Nhãn khớp ảnh thật ở mọi cảnh được soi."))

    f3 = []
    for s in timeline:
        r = got.get(s["id"])
        if r and r.get("product_visible") != "khong" and r.get("label_match") == "khong_doc_duoc":
            f3.append(_item("F3", "warn", f"Cảnh {s['id']}: không đọc được nhãn. {r.get('reason', '')}".strip(),
                            shot=s["id"], frame=frame_of(s["id"])))
    if not any(seen(s["id"]) and got[s["id"]].get("label_match") == "khop" for s in timeline):
        f3.append(_item("F3", "error", "Không cảnh nào có nhãn khớp ảnh thật, không chứng minh được đúng mẫu (F3).",
                        hint="Tạo lại khung đầu hoặc chọn góc cầm sản phẩm thấy rõ nhãn hơn."))
    items += f3 or [_item("F3", "ok", "Có cảnh đọc được nhãn.")]

    other = [s["id"] for s in timeline if got.get(s["id"], {}).get("other_products")]
    for sid in other:
        items.append(_item("F4", "error", f"Cảnh {sid}: có sản phẩm của thương hiệu khác. {got[sid].get('reason', '')}".strip(),
                           shot=sid, frame=frame_of(sid), hint=f"Render lại cảnh {sid} không có sản phẩm lạ."))
    if not other:
        items.append(_item("F4", "ok", "Không có sản phẩm lạ."))
    return items


# ---- policy.json: vân tay, trạng thái, hết hạn, tick ----

POLICY_REL = "policies/tiktok-shop-noi-dung-gio-hang.md"
MANUAL_CODES = ("M1", "M2", "M3", "M4")

# ---- nền tảng cần kiểm (videos/<vid>/platforms.json); không tích = không kiểm policy ----
# Thêm nền tảng sau: một mục ở đây + file policy + luật kiểm riêng. Hiện mọi luật S/F/M là của TikTok Shop.
PLATFORMS = {"tiktok": {"label": "TikTok Shop", "file": POLICY_REL}}
DEFAULT_PLATFORMS = ["tiktok"]   # video cũ chưa có platforms.json: giữ hành vi trước đây
PLATFORMS_FILE = "platforms.json"


def platform_options() -> list[dict]:
    return [{"id": k, "label": v["label"]} for k, v in PLATFORMS.items()]


def check_platforms(value) -> list[str]:
    if not isinstance(value, list) or any(not isinstance(x, str) or x not in PLATFORMS for x in value):
        raise PolicyError("invalid", "Nền tảng không hợp lệ")
    return [k for k in PLATFORMS if k in value]


def load_platforms(vdir: Path) -> list[str]:
    try:
        d = json.loads((Path(vdir) / PLATFORMS_FILE).read_text(encoding="utf-8"))
        items = d.get("platforms") if isinstance(d, dict) else None
        if not isinstance(items, list):
            return list(DEFAULT_PLATFORMS)
    except (OSError, ValueError):
        return list(DEFAULT_PLATFORMS)
    return [k for k in PLATFORMS if k in items]


def save_platforms(vdir: Path, value) -> list[str]:
    items = check_platforms(value)
    p = Path(vdir) / PLATFORMS_FILE
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps({"platforms": items}, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(p)
    return items


def _sha(p: Path | None) -> str | None:
    try:
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()
    except (OSError, TypeError):
        return None


def fingerprint(vdir: Path, policy_file: Path) -> dict:
    vdir = Path(vdir)
    try:
        st = (vdir / f"{vdir.name}.mp4").stat()
        mp4 = f"{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        mp4 = None
    return {"shots": _sha(vdir / "shots.json"), "mp4": mp4, "caption": _sha(vdir / "caption.txt"), "policy": _sha(policy_file)}


def _empty() -> dict:
    return {"items": [], "manual": {}, "frames_checked": False, "inputs_sha": None}


def load(vdir: Path) -> dict:
    try:
        d = json.loads((Path(vdir) / "policy.json").read_text(encoding="utf-8"))
        if not isinstance(d, dict) or not isinstance(d.get("items", []), list) or not isinstance(d.get("manual", {}), dict):
            return _empty()
    except (OSError, ValueError):
        return _empty()
    for k, v in _empty().items():
        d.setdefault(k, v)
    return d


def save(vdir: Path, data: dict) -> None:
    p = Path(vdir) / "policy.json"
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, p)


def required_manual(items: list[dict]) -> list[str]:
    return ["M1", "M2", "M3"] + (["M4"] if needs_m4(items) else [])


def compute_status(data: dict, fp_now: dict) -> str:
    """pass chỉ khi lớp F đã chạy trên đúng đầu vào hiện tại, không còn lỗi, mọi ô bắt buộc đã tick."""
    if not data.get("frames_checked") or data.get("inputs_sha") != fp_now:
        return "unchecked"
    items = data.get("items") or []
    if any(i.get("level") == "error" for i in items):
        return "fail"
    manual = data.get("manual") or {}
    if not all(manual.get(c) is True for c in required_manual(items)):
        return "fail"
    return "pass"


def refresh(vdir: Path, policy_file: Path) -> dict:
    """Đọc policy.json, xử lý hết hạn theo vân tay, trả dữ liệu kèm "status"."""
    data = load(vdir)
    fp = fingerprint(vdir, policy_file)
    old = data.get("inputs_sha")
    if isinstance(old, dict) and old != fp:
        data["stale"] = True
        data["items"] = [i for i in data["items"] if not str(i.get("code", "")).startswith("F")]
        data["frames_checked"] = False
        if old.get("mp4") != fp["mp4"] or old.get("caption") != fp["caption"]:
            for c in ("M2", "M3"):
                data["manual"].pop(c, None)
        data["inputs_sha"] = fp
        save(vdir, data)
    data.setdefault("stale", False)
    return {**data, "status": compute_status(data, fp)}


def set_tick(vdir: Path, code: str, value: bool) -> dict:
    if code not in MANUAL_CODES:
        raise PolicyError("invalid", f"Mã ô tick không hợp lệ: {code}")
    data = load(vdir)
    data["manual"][code] = bool(value)
    save(vdir, data)
    return data


def fix_shot(shots: dict, shot_id: str, action: str, *, ref: str | None = None, pose: str | None = None) -> dict:
    """Sửa một cảnh theo gợi ý F2 (spec §16.2). Thuần: trả bản sao, không sửa đầu vào."""
    out = copy.deepcopy(shots)
    lst = out.get("shots") if isinstance(out, dict) else None
    idx = next((i for i, s in enumerate(lst or []) if isinstance(s, dict) and s.get("id") == shot_id), None)
    if idx is None:
        raise PolicyError("invalid", f"Không có cảnh {shot_id}")
    old = lst[idx]
    if action == "insert":
        if not ref:
            raise PolicyError("invalid", "Chưa chọn ảnh thật")
        new = {"id": old["id"], "type": "insert", "dur": old.get("dur"), "ref": ref, "move": "zoom_in"}
        text = old.get("vo") or old.get("line")
        if text:
            new["vo"] = text
        lst[idx] = new
    elif action == "pose":
        if old.get("type") != "talk":
            raise PolicyError("invalid", "Chỉ cảnh talk mới đổi được tư thế")
        if not pose:
            raise PolicyError("invalid", "Chưa chọn tư thế")
        old["keyframe"] = pose
    else:
        raise PolicyError("invalid", "Cách sửa không hợp lệ")
    return out
