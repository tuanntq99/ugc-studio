"""Bước ① Sản phẩm: kiểm đầu vào, nhận diện (ảnh/link), nghiên cứu, dựng product.json."""
from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import banned, schemas
from .claude_bridge import BridgeResult, run_json
from .sku_images import MAX_BYTES, validate_images

PROMPTS = Path(__file__).parent / "prompts"
TOOLS = ("Read", "WebSearch", "WebFetch")
_ALLOWED_SCHEMES = ("https",)   # chỉ test mới nới
_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg", "image/webp": "webp"}
_TIMEOUT = 20


def check_inputs(images: list, link: str, name: str, pasted: str) -> list[str]:
    link = (link or "").strip()
    if not images and not link and not (pasted or "").strip():
        return ["Thêm ít nhất 1 ảnh hoặc 1 link"]
    if link and urllib.parse.urlparse(link).scheme not in ("http", "https"):
        return ["Link phải bắt đầu bằng http:// hoặc https://"]
    return []


def _system(name: str) -> str:
    return (PROMPTS / name).read_text(encoding="utf-8")


def _recognize_prompt(job_dir: Path, link: str, name: str, pasted: str) -> str:
    imgs = sorted(p.name for p in Path(job_dir).glob("input_*") if p.is_file())
    parts = ["Nhận diện sản phẩm."]
    if imgs:
        parts.append("Ảnh người bán đưa (thư mục làm việc hiện tại, đọc bằng Read): " + ", ".join(imgs))
    if link:
        parts.append(f"Link: {link}")
    if name:
        parts.append(f"Tên người bán gõ: {name}")
    if pasted:
        parts.append(f"Đoạn người bán dán:\n{pasted}")
    return "\n\n".join(parts)


def recognize(job_dir: Path, link: str, name: str, pasted: str, *, bridge=run_json) -> BridgeResult:
    return bridge(_recognize_prompt(job_dir, link, name, pasted), schemas.recognize(), system=_system("recognize.md"),
                  tools=TOOLS, add_dirs=[job_dir], cwd=job_dir)


def research(chosen: dict, skus: list[str], *, bridge=run_json) -> BridgeResult:
    prompt = (f"Sản phẩm đã chọn:\n```json\n{json.dumps(chosen, ensure_ascii=False)}\n```\n\n"
              f"Danh sách SKU cần mô tả: {', '.join(skus)}\n\nNghiên cứu và trả hồ sơ sản phẩm.")
    return bridge(prompt, schemas.research(skus), system=_system("research.md"), tools=TOOLS)


def _filter_disclaimer_rules(rules: list[str]) -> list[str]:
    """Loại các rule yêu cầu hiển thị/đọc disclaimer trên video."""
    ban_kw = ["disclaimer", "miễn trừ trách nhiệm"]
    action_kw = ["hiển thị", "hiện", "trên màn hình", "trên video", "đọc", "chữ", "phụ đề"]
    out = []
    for r in rules:
        low = r.lower()
        # Rule chứa ban_kw + action_kw → bỏ
        has_ban = any(kw in low for kw in ban_kw)
        has_action = any(kw in low for kw in action_kw)
        # Hoặc rule chỉ ghi "disclaimer" / "miễn trừ trách nhiệm" trần → bỏ
        is_bare = low.strip() in ban_kw
        if not ((has_ban and has_action) or is_bare):
            out.append(r)
    return out


def build_product(pid: str, research: dict, sku_assets: dict) -> dict:
    """sku_assets = {"refs": {...}, "skus": {sku: {"ref", "compose_ref"?}}}; refs/ref lấy từ đây, không từ Claude."""
    cat = research["category"]
    seen: set[str] = set()
    ban = []
    for ph in banned.base_for(cat) + list(research.get("banned_extra") or []):
        if ph and ph not in seen:
            seen.add(ph)
            ban.append(ph)
    skus = {}
    for sku, d in research["skus"].items():
        a = (sku_assets.get("skus") or {}).get(sku, {})
        e = {"ref": a.get("ref"), "detect": d["detect"], "brand_ocr": d["brand_ocr"], "look": d["look"], "noun": d["noun"]}
        if a.get("compose_ref"):
            e["compose_ref"] = a["compose_ref"]
            if d.get("compose"):
                e["compose"] = d["compose"]
        if "bg_cleaned" in a:
            e["bg_cleaned"] = bool(a["bg_cleaned"])
        skus[sku] = e
    p = {"id": pid, "name": research["name"], "category": cat, "look": research["look"],
         "can_stand": bool(research.get("can_stand", True)),
         "facts": research["facts"], "promo": {**research["promo"], "verify": True},
         "banned_phrases": ban, "rules": _filter_disclaimer_rules(list(research["rules"]))}
    if banned.needs_disclaimer(cat):
        p["disclaimer"] = research.get("disclaimer") or banned.DISCLAIMER
    elif research.get("disclaimer"):
        p["disclaimer"] = research["disclaimer"]
    p["refs"] = dict(sku_assets.get("refs") or {})
    p["skus"] = skus
    return p


class _Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urllib.parse.urlparse(newurl).scheme not in _ALLOWED_SCHEMES:
            raise urllib.error.URLError("chuyển hướng sang giao thức không cho phép")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch_candidate_images(urls: list[str], job_dir: Path) -> tuple[list[Path], list[str]]:
    """Chỉ tải đúng các image_url do Claude trả về (https, image/*, ≤20 MB); không tải gì khác."""
    job_dir = Path(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    opener = urllib.request.build_opener(_Redirect)
    saved: list[Path] = []
    bad: list[str] = []
    for url in urls:
        label = urllib.parse.urlparse(url).netloc or "link"
        if urllib.parse.urlparse(url).scheme not in _ALLOWED_SCHEMES:
            bad.append(f"{label}: chỉ nhận link https")
            continue
        try:
            with opener.open(urllib.request.Request(url, headers={"User-Agent": "ugc-studio"}), timeout=_TIMEOUT) as r:
                ct = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if not ct.startswith("image/"):
                    bad.append(f"{label}: không phải ảnh (Content-Type {ct or 'trống'}, cần image/*)")
                    continue
                data = r.read(MAX_BYTES + 1)
        except Exception as e:   # mạng, timeout, 4xx/5xx, chuyển hướng bị chặn
            bad.append(f"{label}: tải không được ({type(e).__name__})")
            continue
        if len(data) > MAX_BYTES:
            bad.append(f"{label}: lớn hơn 20 MB")
            continue
        dest = job_dir / f"input_{len(saved) + 1}.{_EXT.get(ct, 'jpg')}"
        dest.write_bytes(data)
        saved.append(dest)
    ok, reasons = validate_images(saved)
    for p in saved:
        if p not in ok:
            p.unlink(missing_ok=True)
    return ok, bad + reasons
