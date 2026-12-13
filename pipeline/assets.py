"""Tra đường dẫn và mô tả tài sản theo bộ ba nhân vật × bối cảnh × sản phẩm.

Khung đầu: chars/<nhân vật>/keyframes/<bối cảnh>/<sản phẩm>/<tư thế>.png
           chars/<nhân vật>/keyframes/<bối cảnh>/<tư thế>.png   (tư thế không cần sản phẩm)
Tư thế khai báo một lần ở actions/poses.json, dùng chung cho mọi nhân vật.
"""
import json
import os

import cfg

ROOT = cfg.data_root()  # real-character/


def load(rel: str) -> dict:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return json.load(f)


def poses() -> dict:
    return load("actions/poses.json")["poses"]


def keyframe_dir(char_id: str, loc: str, product: str = "") -> str:
    return f"chars/{char_id}/keyframes/{loc}" + (f"/{product}" if product else "")


def keyframe_path(char_id: str, loc: str, product: str, pose: str) -> str:
    """Đường dẫn tương đối (từ real-character/) của khung đầu."""
    need = poses()[pose]["product"]
    return f"{keyframe_dir(char_id, loc, product if need else '')}/{pose}.png"


def fill(text: str, char: dict, loc: dict | None = None, sku: dict | None = None) -> str:
    """Thay chỗ giữ {Sub} {sub} {Pos} {pos} {item} {spot} {surface}; giữ nguyên {product}."""
    pr = char.get("identity", {}).get("pronouns", {"sub": "she", "pos": "her"})
    comp = (loc or {}).get("compose", {})
    rep = {"{Sub}": pr["sub"].capitalize(), "{sub}": pr["sub"], "{Pos}": pr["pos"].capitalize(), "{pos}": pr["pos"],
           "{item}": (sku or {}).get("noun", "product"),
           "{spot}": comp.get("spot", "the table"), "{surface}": comp.get("surface", "the tabletop")}
    for k, v in rep.items():
        text = text.replace(k, v)
    return text


def pose_text(char: dict, loc: dict, pose: str) -> str:
    """Mô tả tư thế cho prompt video ({product} còn để thay bằng product.look)."""
    return fill(poses()[pose]["video"], char, loc)


def compose_prompt(char: dict, loc: dict, sku: dict | None, pose: str) -> str:
    """Prompt Qwen ghép ảnh: ảnh 1 = mặt, ảnh 2 = sản phẩm (nếu có), ảnh cuối = phòng."""
    idt, comp = char["identity"], loc["compose"]
    pos = idt["pronouns"]["pos"]
    head = (f"Picture 1 is the {idt['noun']}: keep {pos} exact face, eyes, nose, lips, skin tone, {idt['keep']}.")
    if sku:
        refs = (f"Create one realistic vertical photo from three references. {head} Picture 2 is the product: "
                f"{sku['compose']}; keep the label design and text exactly. Picture 3 is the room: {comp['room']}.")
        tail = (f"Same {comp['light'].lower()} on {pos} face and on the {sku['noun']}, natural reflections and a subtle "
                f"shadow from {pos} hand")
    else:
        refs = (f"Create one realistic vertical photo from two references. {head} "
                f"Picture 2 is the room: {comp['room']}.")
        tail = f"{comp['light']} on {pos} face"
    body = fill(poses()[pose]["compose"], char, loc, sku)
    return (f"{refs}\n{body}\n{tail}, realistic skin texture with pores, natural colors, slight phone camera grain, "
            f"no studio lighting, no text overlay, no watermark.")
