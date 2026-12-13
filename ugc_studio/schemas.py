"""JSON schema cho claude -p, enum dựng động từ ngữ cảnh."""
from . import voices

MOVES = ["zoom_in", "zoom_out", "pan", "hold"]
TYPES = ["talk", "action", "insert", "library"]


def shot(ctx: dict) -> dict:
    poses = [p["name"] for p in ctx["poses"] if p["has_keyframe"]]
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "id": {"type": "string"},
            "type": {"enum": TYPES},
            "dur": {"type": "number", "minimum": 1, "maximum": 6},
            "keyframe": {"enum": poses},
            "line": {"type": "string"},
            "vo": {"type": "string"},
            "action": {"enum": [a["name"] for a in ctx["actions"]]},
            "ref": {"enum": ctx["product"]["refs"]},
            "move": {"enum": MOVES},
            "direction": {"type": "string"},
            "note": {"type": "string"},
            "mood": {"enum": list(voices.MOOD_KEYS)},
            "verify_promo": {"type": "boolean"},
        },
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
        "skus": _obj({s: sku for s in skus}, list(skus)),
    }, ["name", "category", "look", "facts", "promo", "banned_extra", "rules", "skus"])


def angles(n: int = 3) -> dict:
    ang = _obj({
        "title": {"type": "string"},
        "hook": {"type": "string"},
        "outline": {"type": "array", "minItems": 4, "maxItems": 7, "items": {"type": "string"}},
        "why": {"type": "string"},
        "est_s": {"type": "number"},
    }, ["title", "hook", "outline", "why", "est_s"])
    return _obj({"angles": {"type": "array", "minItems": 2, "maxItems": max(2, min(3, n)), "items": ang}}, ["angles"])
