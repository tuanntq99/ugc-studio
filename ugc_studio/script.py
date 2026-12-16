"""Viết storyboard bằng Claude, kiểm bằng validate_shots, sửa tối đa 1 lần."""
from __future__ import annotations

import copy
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import patterns, schemas
from .claude_bridge import run_json
from .paths import DATA_ROOT, SCRIPTS
from .validate import check_shots

PROMPTS = Path(__file__).parent / "prompts"
# Bản sao của scripts/pace.py (CI không có scripts/); test_pace_keys_match_pipeline giữ hai bên trùng.
PACE_KEYS = ("vua", "gon", "sat")
PACE_TOTAL = {"vua": (18, 25), "gon": (20, 27.5), "sat": (22.5, 31)}
DEFAULT_PACE = "sat"   # storyboard mới; video cũ không có `pace` = "vua"
LIMITS = {"total": list(PACE_TOTAL[DEFAULT_PACE]), "total_by_pace": {k: list(v) for k, v in PACE_TOTAL.items()},
          "talk_max": round(81 / 25, 2), "rate_max": 4.6}
FIXED = {"fps": 25, "size": [720, 1280], "overlays": []}


@dataclass
class StoryboardResult:
    shots: dict | None
    issues: list[dict] = field(default_factory=list)
    attempts: int = 0
    seconds: float = 0.0
    error: str | None = None


def _load(rel: str) -> dict:
    return json.loads((DATA_ROOT / rel).read_text(encoding="utf-8"))


def storyboard_context(product_id: str, char_id: str, location: str) -> dict:
    import sys
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    from assets import keyframe_path, poses

    prod = _load(f"products/{product_id}/product.json")
    cat = _load("actions/catalog.json")["actions"]
    can_stand = bool(prod.get("can_stand", True))
    pose_list = []
    for name, p in poses().items():
        needs_standing = bool(p.get("needs_standing")) or (name == "table_hands")
        if not can_stand and needs_standing:
            continue
        kf = keyframe_path(char_id, location, product_id, name)
        pose_list.append({"name": name, "needs_product": bool(p.get("product")),
                          "has_keyframe": (DATA_ROOT / kf).exists()})
    return {
        "product": {"name": prod["name"], "facts": prod["facts"]["items"], "promo": prod.get("promo", {}).get("items", []),
                    "banned_phrases": prod["banned_phrases"], "rules": prod["rules"], "refs": list(prod.get("refs") or {}),
                    "broll": list(prod.get("broll") or {}),
                    "skus": list(prod.get("skus", {})), "can_stand": can_stand},
        "poses": pose_list,
        "actions": [{"name": k, "type": a["type"], "max_s": a["max_s"], "status": a["status"]} for k, a in cat.items()],
        "limits": LIMITS,
        "allow_insert": False,
        "allow_sku_broll": False,
        "example": json.loads((PROMPTS / "example_shots.json").read_text(encoding="utf-8")),   # đi kèm app, máy mới không có videos/
    }


def pace_of(shots: dict) -> str:
    p = shots.get("pace") if isinstance(shots, dict) else None
    return p if p in PACE_KEYS else "vua"


def _compose(name: str, pace: str = DEFAULT_PACE) -> str:
    s = (PROMPTS / name).read_text(encoding="utf-8")
    lo, hi = PACE_TOTAL[pace]
    return (s.replace("{{TALK_MAX}}", str(LIMITS["talk_max"])).replace("{{TOTAL_MIN}}", str(lo))
             .replace("{{TOTAL_MAX}}", str(hi)).replace("{{RATE_MAX}}", str(LIMITS["rate_max"]))
             .replace("{{SPOKEN_RULES}}", (PROMPTS / "spoken_rules.md").read_text(encoding="utf-8")))


def system_prompt() -> str:
    return _compose("storyboard.md")


def _user_prompt(ctx: dict, angle: dict, prev: dict | None, errors: list[dict], *, pattern: dict | None = None) -> str:
    ex = {"shots": ctx["example"]["shots"]}
    data = {k: ctx[k] for k in ("product", "poses", "actions", "limits")}
    parts = [f"Ngữ cảnh:\n```json\n{json.dumps(data, ensure_ascii=False)}\n```",
             f"Ví dụ một storyboard đã đạt (sản phẩm khác có thể khác lời):\n```json\n{json.dumps(ex, ensure_ascii=False)}\n```",
             f"Hướng kể được chọn:\n```json\n{json.dumps(angle, ensure_ascii=False)}\n```"]
    if pattern is not None:
        parts.append(patterns.format_for_prompt(pattern))
    if prev is not None:
        parts.append(f"Bản trước:\n```json\n{json.dumps({'shots': prev['shots']}, ensure_ascii=False)}\n```")
        parts.append("Máy kiểm báo lỗi sau, sửa hết, giữ nguyên phần không lỗi:\n"
                     + "\n".join(f"- {e['msg']}" for e in errors))
    else:
        parts.append("Viết storyboard.")
    return "\n\n".join(parts)


def _assemble(data: dict, vid: str, char_id: str, product_id: str, location: str,
              *, pace: str = DEFAULT_PACE, pattern_id: str | None = None) -> dict:
    shots = []
    for i, s in enumerate(data.get("shots", []), 1):
        s = {k: v for k, v in s.items() if v not in (None, "")}
        s["id"] = f"s{i}"
        shots.append(s)
    out = {"id": vid, "char": char_id, "product": product_id, "location": location, **FIXED,
           "pace": pace if pace in PACE_KEYS else DEFAULT_PACE, "shots": shots}
    if pattern_id:
        out["pattern_id"] = pattern_id
    return out


def write_storyboard(ctx: dict, angle: dict, *, vid: str, char_id: str, location: str, product_id: str,
                     fix_once: bool = True, bridge=run_json, log: list | None = None,
                     pattern: dict | None = None) -> StoryboardResult:
    t0 = time.monotonic()
    pace = pattern.get("pace_hint") if pattern and pattern.get("pace_hint") in PACE_KEYS else DEFAULT_PACE
    pat_id = pattern.get("id") if pattern else None
    if pace != DEFAULT_PACE:
        ctx = {**ctx, "limits": {**ctx["limits"], "total": list(PACE_TOTAL[pace])}}
    schema, system = schemas.storyboard(ctx), _compose("storyboard.md", pace)
    prev, errors, attempts = None, [], 0
    while True:
        attempts += 1
        r = bridge(_user_prompt(ctx, angle, prev, errors, pattern=pattern), schema, system=system)
        if not r.ok:
            return StoryboardResult(prev, errors, attempts, time.monotonic() - t0, f"{r.kind}: {r.error}")
        prev = _assemble(r.data, vid, char_id, product_id, location, pace=pace, pattern_id=pat_id)
        items = check_shots(prev)
        errors = [i for i in items if i["level"] == "error"]
        if log is not None:
            log.append({"attempt": attempts, "seconds": round(r.seconds, 1), "errors": [e["msg"] for e in errors],
                        "other": [f"{i['level']}: {i['msg']}" for i in items if i["level"] != "error"]})
        if not errors or not fix_once or attempts >= 2:
            return StoryboardResult(prev, items, attempts, time.monotonic() - t0, None)


CLAIM_WORDS = ["giúp", "trị", "làm trắng", "giảm", "hết", "ngăn", "chống", "hỗ trợ", "hạn chế", "đẹp da", "sáng da"]
_SAFE_PHRASES = [r"giá\s*trị", r"trị\s*giá"]


def _has_claim(word: str, text: str) -> bool:
    """Kiểm tra có claim word với word boundary, loại trừ cụm an toàn."""
    text_low = text.lower()
    # Xóa các cụm an toàn trước
    for safe in _SAFE_PHRASES:
        text_low = re.sub(safe, " ", text_low, flags=re.I)
    # Tìm word với boundary
    pattern = r"(?<!\w)" + re.escape(word) + r"(?!\w)"
    return bool(re.search(pattern, text_low))


def _ctx_json(ctx: dict) -> str:
    data = {k: ctx[k] for k in ("product", "poses", "actions", "limits")}
    return f"Ngữ cảnh:\n```json\n{json.dumps(data, ensure_ascii=False)}\n```"


def suggest_angles(ctx: dict, *, n: int = 3, pattern: dict | None = None, bridge=run_json):
    pace = pattern.get("pace_hint") if pattern and pattern.get("pace_hint") in PACE_KEYS else DEFAULT_PACE
    if pattern is not None:
        prompt = f"{_ctx_json(ctx)}\n\n{patterns.format_for_prompt(pattern)}\n\nĐề xuất {max(2, min(3, n))} hướng kể."
    else:
        prompt = f"{_ctx_json(ctx)}\n\nĐề xuất {max(2, min(3, n))} hướng kể."
    return bridge(prompt, schemas.angles(n), system=_compose("angles.md", pace), tools=())


def rewrite_shot(ctx: dict, shots: dict, shot_id: str, hint: str, *, bridge=run_json):
    board = json.dumps({"shots": shots["shots"]}, ensure_ascii=False)
    pace = pace_of(shots)
    ctx = {**ctx, "limits": {**ctx["limits"], "total": list(PACE_TOTAL[pace])}}   # video Vừa không nhận khoảng của Dồn dập
    prompt = (f"{_ctx_json(ctx)}\n\nStoryboard hiện tại:\n```json\n{board}\n```\n\n"
              f"Viết lại cảnh `{shot_id}`. Gợi ý của người dùng: {hint or '(không có)'}")
    r = bridge(prompt, schemas.shot(ctx), system=_compose("rewrite.md", pace), tools=())
    if r.ok and isinstance(r.data, dict):
        r.data = {**r.data, "id": shot_id}
    return r


def replace_shot(shots: dict, shot_id: str, new_shot: dict) -> dict:
    out = copy.deepcopy(shots)
    out["shots"] = [{**copy.deepcopy(new_shot), "id": shot_id} if s.get("id") == shot_id else s for s in out["shots"]]
    return out


def facts_warnings(shots: dict, facts: list[str]) -> list[dict]:
    blob = "\n".join(f.lower() for f in facts)
    out = []
    for s in shots.get("shots", []):
        text = " ".join(s.get(k) or "" for k in ("line", "vo")).lower()
        bad = [w for w in CLAIM_WORDS if _has_claim(w, text) and not _has_claim(w, blob)]
        if bad:
            out.append({"shot": s.get("id"), "level": "warn", "code": "claim_outside_facts",
                        "msg": f"Cảnh {s.get('id')} nói công dụng không có trong facts: " + ", ".join(bad)})
    return out


def split_issues(items: list[dict]) -> dict:
    return {"blocking": [i for i in items if i["level"] == "error"],
            "keyframe": [i for i in items if i["level"] == "keyframe"],
            "warn": [i for i in items if i["level"] == "warn"]}
