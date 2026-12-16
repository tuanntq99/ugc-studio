"""JSON schema cho claude -p, enum dựng động từ ngữ cảnh."""
from . import voices

MOVES = ["zoom_in", "zoom_out", "pan", "hold"]
TYPES = ["talk", "action", "insert", "library", "broll"]


def shot(ctx: dict) -> dict:
    poses = [p["name"] for p in ctx.get("poses") or []]
    actions = [a["name"] for a in ctx.get("actions") or []]
    prod = ctx.get("product") or {}
    refs = list(prod.get("refs") or [])
    brolls = list(prod.get("broll") or [])
    skus = list(prod.get("skus") or [])
    allow_insert = ctx.get("allow_insert") is not False and bool(refs)
    allow_sku_broll = ctx.get("allow_sku_broll") is not False
    allow_broll = bool(brolls) or (allow_sku_broll and bool(skus))
    types = [
        t for t in TYPES
        if (t != "insert" or allow_insert)
        and (t != "broll" or allow_broll)
        and (t not in ("action", "library") or actions)
    ]
    props: dict = {
        "id": {"type": "string"},
        "type": {"enum": types or ["talk"]},
        "dur": {"type": "number", "minimum": 1, "maximum": 6},
        "line": {"type": "string"},
        "vo": {"type": "string"},
        "direction": {"type": "string"},
        "note": {"type": "string"},
        "mood": {"enum": list(voices.MOOD_KEYS)},
        "verify_promo": {"type": "boolean"},
    }
    if poses:
        props["keyframe"] = {"enum": poses}
    if actions:
        props["action"] = {"enum": actions}
    if allow_insert:
        props["ref"] = {"enum": refs}
    if brolls:
        props["broll"] = {"enum": brolls}
    if skus:
        props["sku"] = {"enum": skus}
    if allow_insert or allow_broll:
        props["move"] = {"enum": MOVES}
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": props,
        "required": ["id", "type", "dur"],
    }


def storyboard(ctx: dict) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"shots": {"type": "array", "minItems": 4, "maxItems": 12, "items": shot(ctx)}},
        "required": ["shots"],
    }


def _obj(props: dict, required: list[str]) -> dict:
    return {"type": "object", "additionalProperties": False, "properties": props, "required": required}


def _strs() -> dict:
    return {"type": "array", "items": {"type": "string"}}


def recognize() -> dict:
    cand = _obj({
        "name": {"type": "string"},
        "source_url": {"type": "string"},
        "image_url": {"type": "string"},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "evidence": {"type": "string"},
        "question": {"type": "string"},
    }, ["name", "confidence", "evidence"])
    return _obj({
        "candidates": {"type": "array", "maxItems": 3, "items": cand},
        "blocked_pages": _strs(),
    }, ["candidates", "blocked_pages"])


def research(skus: list[str]) -> dict:
    sku = _obj({k: {"type": "string"} for k in ("noun", "detect", "brand_ocr", "look", "compose")},
               ["noun", "detect", "brand_ocr", "look"])
    return _obj({
        "name": {"type": "string"},
        "category": {"type": "string"},
        "look": {"type": "string"},
        "facts": _obj({"source": {"type": "string"}, "items": _strs()}, ["source", "items"]),
        "promo": _obj({"verify": {"type": "boolean"}, "note": {"type": "string"}, "items": _strs()},
                      ["verify", "note", "items"]),
        "banned_extra": _strs(),
        "rules": _strs(),
        "disclaimer": {"type": "string"},
        "can_stand": {"type": "boolean"},
        "skus": _obj({s: sku for s in skus}, list(skus)),
    }, ["name", "category", "look", "facts", "promo", "banned_extra", "rules", "can_stand", "skus"])


def angles(n: int = 3) -> dict:
    ang = _obj({
        "title": {"type": "string"},
        "hook": {"type": "string"},
        "outline": {"type": "array", "minItems": 4, "maxItems": 7, "items": {"type": "string"}},
        "why": {"type": "string"},
        "est_s": {"type": "number"},
    }, ["title", "hook", "outline", "why", "est_s"])
    return _obj({"angles": {"type": "array", "minItems": 2, "maxItems": max(2, min(3, n)), "items": ang}}, ["angles"])


def pattern() -> dict:
    """JSON schema cho Claude tổng hợp công thức kịch bản Tầng 2 từ nhiều video mẫu."""
    beat = _obj({
        "role": {"type": "string"},
        "type": {"enum": ["talk", "action", "library"]},
        "dur_range": {"type": "array", "minItems": 2, "maxItems": 2, "items": {"type": "number", "minimum": 1.0, "maximum": 6.0}},
        "mood": {"enum": ["hoi", "haohung", "nhonhe", "chot"]},
        "guide": {"type": "string"},
    }, ["role", "type", "dur_range", "mood", "guide"])
    return _obj({
        "name": {"type": "string"},
        "categories": _strs(),
        "pace_hint": {"enum": ["vua", "gon", "sat"]},
        "hooks": {"type": "array", "minItems": 1, "maxItems": 6, "items": {"type": "string"}},
        "beats": {"type": "array", "minItems": 3, "maxItems": 8, "items": beat},
        "style_notes": _strs(),
        "avoid": _strs(),
    }, ["name", "categories", "pace_hint", "hooks", "beats", "style_notes", "avoid"])
