"""Quản lý nhân vật (tạo, sửa thông tin, ảnh các hướng, bối cảnh, liệt kê khung đầu)."""
import json
import os
import re
import shutil
import tempfile
from pathlib import Path

from PIL import Image, ImageOps

from . import paths, sku_images, store

SKU_KEY = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
VIEWS = ("front", "three_quarter_left", "three_quarter_right", "left", "right", "full")
VIEW_LABELS = {
    "front": "Chính diện",
    "three_quarter_left": "Nghiêng trái 3/4",
    "three_quarter_right": "Nghiêng phải 3/4",
    "left": "Góc trái",
    "right": "Góc phải",
    "full": "Toàn thân",
}
GENDERS = {
    "female": {"noun": "woman", "pronouns": {"sub": "she", "pos": "her"}},
    "male": {"noun": "man", "pronouns": {"sub": "he", "pos": "his"}},
}
IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_SIDE = 2048
DEFAULT_KEEP = "same face, natural Vietnamese features, consistent hair and clothing"
DEFAULT_TALK_STYLE = (
    "facing camera, calm confident smile, holding the product near chest level, "
    "natural mouth movement and hand gesture"
)
DEFAULT_ACTION_SILENT = (
    "natural body motion matching the beat, keeping the product label legible if visible, "
    "mouth gently closed or relaxed smile, not speaking"
)


def _root(root=None) -> Path:
    return Path(root) if root is not None else paths.DATA_ROOT


def _key(val, what: str = "nhân vật") -> str:
    if not isinstance(val, str) or len(val) > 40 or not SKU_KEY.match(val):
        raise ValueError(f"Mã {what} không hợp lệ (chỉ dùng chữ thường a-z, số 0-9, '-' hoặc '_', tối đa 40 ký tự)")
    return val


def _inside(p: Path, base: Path) -> Path:
    r = Path(p).resolve()
    r.relative_to(Path(base).resolve())
    return r


def _is_usable_img(p: Path) -> bool:
    name = p.name.lower()
    if not p.is_file() or p.suffix.lower() not in IMG_EXTS:
        return False
    if ".bak." in name or name.endswith(".tmp") or "_pick." in name:
        return False
    if name.startswith("_review_") or name.startswith("compare_"):
        return False
    return True


def _rel(p: Path, root: Path) -> str:
    return p.resolve().relative_to(root.resolve()).as_posix()


def _text(val, what: str, max_len: int, *, required: bool = False) -> str:
    s = val.strip() if isinstance(val, str) else ""
    if required and not s:
        raise ValueError(f"{what} không được để trống")
    if len(s) > max_len:
        raise ValueError(f"{what} không được quá {max_len} ký tự")
    return s


def _gender_fields(gender) -> tuple[str, dict]:
    g = gender if gender is not None else "female"
    if g not in GENDERS:
        raise ValueError("Giới tính chỉ nhận 'female' hoặc 'male'")
    spec = GENDERS[g]
    return spec["noun"], dict(spec["pronouns"])


def _read_char(cid: str, root: Path) -> tuple[Path, dict]:
    cid = _key(cid, "nhân vật")
    p = root / "chars" / cid / "char.json"
    if not p.is_file():
        raise ValueError("Không tìm thấy nhân vật")
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("char.json của nhân vật bị hỏng")
    if not isinstance(d, dict):
        raise ValueError("char.json của nhân vật bị hỏng")
    return p, d


def _write_char(p: Path, d: dict) -> None:
    if p.exists():
        store.backup(p)
    store.atomic_write_json(p, d)


def _save_png(src: Path, dst: Path) -> None:
    src = Path(src)
    ok, bad = sku_images.validate_images([src])
    if not ok:
        raise ValueError(bad[0] if bad else "Ảnh không hợp lệ")
    dst.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(ok[0]) as im:
        im = ImageOps.exif_transpose(im)
        im.info.clear()
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            bg = Image.new("RGB", im.size, (255, 255, 255))
            rgba = im.convert("RGBA")
            bg.paste(rgba, mask=rgba.split()[3])
            im = bg
        else:
            im = im.convert("RGB")
        if max(im.size) > MAX_SIDE:
            im.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
        fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=dst.name + ".", suffix=".tmp")
        os.close(fd)
        try:
            im.save(tmp, "PNG")
            if dst.exists():
                store.backup(dst)
            os.replace(tmp, dst)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


def list_chars(root=None) -> list[dict]:
    root = _root(root)
    chars_dir = root / "chars"
    if not chars_dir.is_dir():
        return []
    out = []
    for f in sorted(chars_dir.glob("*/char.json")):
        cid = f.parent.name
        if len(cid) > 40 or not SKU_KEY.match(cid):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict):
            continue
        locs = d.get("locations")
        ident = d.get("identity") if isinstance(d.get("identity"), dict) else {}
        face = ident.get("face")
        thumb = None
        if isinstance(face, str) and face.strip():
            try:
                fp = _inside(root / face, root)
                if fp.is_file():
                    thumb = _rel(fp, root)
            except (ValueError, OSError):
                thumb = None
        if not thumb:
            fallback = f.parent / "identity" / "face_front.png"
            if fallback.is_file():
                thumb = _rel(fallback, root)
        out.append({
            "id": cid,
            "name": d.get("name") or cid,
            "note": d.get("note") or "",
            "locations": [k for k in locs if isinstance(k, str) and SKU_KEY.match(k)] if isinstance(locs, dict) else [],
            "thumb": thumb,
        })
    return out


def _safe_file_rel(rel_val, root: Path) -> str | None:
    if not isinstance(rel_val, str) or not rel_val.strip():
        return None
    try:
        p = _inside(root / rel_val, root)
        if p.is_file():
            return _rel(p, root)
    except (ValueError, OSError):
        return None
    return None


def get_char(cid: str, root=None) -> dict:
    root = _root(root)
    _, d = _read_char(cid, root)
    cdir = root / "chars" / cid
    ident = d.get("identity") if isinstance(d.get("identity"), dict) else {}
    noun = ident.get("noun") if ident.get("noun") in ("woman", "man") else "woman"
    gender = "male" if noun == "man" else "female"
    pronouns = ident.get("pronouns") if isinstance(ident.get("pronouns"), dict) else dict(GENDERS[gender]["pronouns"])
    keep = ident.get("keep") or ""
    face_rel = _safe_file_rel(ident.get("face"), root) or _safe_file_rel(f"chars/{cid}/identity/face_front.png", root)
    views_cfg = ident.get("views") if isinstance(ident.get("views"), dict) else {}

    seen_rels = set()
    views = []
    for k in VIEWS:
        cand = views_cfg.get(k)
        if not cand and k == "front":
            cand = ident.get("face") or f"chars/{cid}/identity/face_front.png"
        elif not cand:
            cand = f"chars/{cid}/identity/view_{k}.png"
        rel = _safe_file_rel(cand, root)
        if rel:
            seen_rels.add(rel)
        views.append({
            "key": k,
            "label": VIEW_LABELS[k],
            "rel": rel,
            "exists": rel is not None,
            "primary": k == "front",
        })

    # Nếu trong identity/ còn ảnh góc khác đặt sẵn trước đây thì vẫn liệt kê để xem trong app
    id_dir = cdir / "identity"
    if id_dir.is_dir():
        for p in sorted(id_dir.iterdir()):
            if _is_usable_img(p):
                rel = _rel(p, root)
                if rel not in seen_rels:
                    seen_rels.add(rel)
                    views.append({
                        "key": f"extra_{p.stem}",
                        "label": p.stem.replace("_", " "),
                        "rel": rel,
                        "exists": True,
                        "primary": False,
                        "extra": True,
                    })

    locs = []
    raw_locs = d.get("locations") if isinstance(d.get("locations"), dict) else {}
    for lid, cfg in raw_locs.items():
        if not isinstance(lid, str) or not SKU_KEY.match(lid) or not isinstance(cfg, dict):
            continue
        rel = _safe_file_rel(cfg.get("ref"), root) or _safe_file_rel(f"chars/{cid}/locations/{lid}.png", root)
        locs.append({
            "id": lid,
            "ref": rel,
            "exists": rel is not None,
            "prompt": cfg.get("prompt") or "",
            "compose": cfg.get("compose") if isinstance(cfg.get("compose"), dict) else {},
        })

    keyframes = []
    kf_dir = cdir / "keyframes"
    if kf_dir.is_dir():
        for loc_p in sorted(p for p in kf_dir.iterdir() if p.is_dir()):
            loc = loc_p.name
            shared = loc_p / "free.png"
            if shared.is_file():
                keyframes.append({
                    "location": loc,
                    "product": "_shared",
                    "pose": "free",
                    "rel": _rel(shared, root),
                })
            for prod_p in sorted(p for p in loc_p.iterdir() if p.is_dir()):
                prod = prod_p.name
                for img_p in sorted(prod_p.iterdir()):
                    if _is_usable_img(img_p):
                        keyframes.append({
                            "location": loc,
                            "product": prod,
                            "pose": img_p.stem,
                            "rel": _rel(img_p, root),
                        })

    sheets = []
    sh_dir = cdir / "sheet"
    if sh_dir.is_dir():
        for p in sorted(sh_dir.iterdir()):
            if _is_usable_img(p):
                sheets.append({"name": p.stem, "rel": _rel(p, root)})

    return {
        "id": cid,
        "name": d.get("name") or cid,
        "note": d.get("note") or "",
        "look": d.get("look") or "",
        "gender": gender,
        "identity": {"face": face_rel, "noun": noun, "keep": keep, "pronouns": pronouns},
        "views": views,
        "locations": locs,
        "keyframes": keyframes,
        "sheets": sheets,
    }


def create_char(
    cid: str,
    data: dict,
    face_src: Path,
    loc_id: str | None = None,
    loc_data: dict | None = None,
    loc_ref_src: Path | None = None,
    root=None,
) -> dict:
    root = _root(root)
    cid = _key(cid, "nhân vật")
    if not isinstance(data, dict):
        raise ValueError("Thông tin nhân vật không hợp lệ")
    cdir = root / "chars" / cid
    if (cdir / "char.json").exists():
        raise ValueError(f"Mã nhân vật '{cid}' đã tồn tại")

    name = _text(data.get("name"), "Tên nhân vật", 80, required=True)
    look = _text(data.get("look"), "Mô tả ngoại hình", 600, required=True)
    note = _text(data.get("note") or "", "Ghi chú", 200)
    keep = _text(data.get("keep") or DEFAULT_KEEP, "Đặc điểm giữ xuyên suốt", 400)
    noun, pronouns = _gender_fields(data.get("gender"))

    if face_src is None:
        raise ValueError("Cần chọn ảnh gương mặt chính diện")

    locs = {}
    if loc_ref_src is not None:
        lid = _key(loc_id or "vanity", "bối cảnh")
        ld = loc_data if isinstance(loc_data, dict) else {}
        lprompt = _text(ld.get("prompt") or "clean cozy indoor room, soft natural daylight", "Mô tả bối cảnh", 400)
        comp = ld.get("compose") if isinstance(ld.get("compose"), dict) else {
            "room": "indoor room",
            "spot": "at the table",
            "surface": "tabletop",
            "light": "soft natural daylight",
        }
        locs[lid] = {"ref": f"chars/{cid}/locations/{lid}.png", "prompt": lprompt, "compose": comp}

    existed_dir = cdir.exists()
    try:
        face_rel = f"chars/{cid}/identity/face_front.png"
        _save_png(Path(face_src), cdir / "identity" / "face_front.png")
        if loc_ref_src is not None:
            lid = next(iter(locs))
            _save_png(Path(loc_ref_src), cdir / "locations" / f"{lid}.png")
        doc = {
            "id": cid,
            "name": name,
            "note": note,
            "look": look,
            "identity": {
                "face": face_rel,
                "noun": noun,
                "keep": keep,
                "pronouns": pronouns,
                "views": {"front": face_rel},
            },
            "locations": locs,
            "talk": {"seed": 7, "steps": 4, "audio_scale": 1.0, "style": DEFAULT_TALK_STYLE},
            "action": {"seed": 7, "steps": 4, "silent": DEFAULT_ACTION_SILENT},
            "voice": {
                "engine": "voxcpm2",
                "mode": "continuation",
                "pick": "lively",
                "ref_wav": "",
                "ref_text": "",
                "roomtone": "",
                "speed": 1.0,
            },
        }
        _write_char(cdir / "char.json", doc)
    except BaseException:
        if not existed_dir and cdir.exists():
            shutil.rmtree(cdir, ignore_errors=True)
        raise
    return get_char(cid, root)


def update_char(cid: str, patch: dict, root=None) -> dict:
    root = _root(root)
    if not isinstance(patch, dict):
        raise ValueError("Dữ liệu cập nhật không hợp lệ")
    p, d = _read_char(cid, root)
    ident = d.setdefault("identity", {})
    if "name" in patch:
        d["name"] = _text(patch["name"], "Tên nhân vật", 80, required=True)
    if "look" in patch:
        d["look"] = _text(patch["look"], "Mô tả ngoại hình", 600, required=True)
    if "note" in patch:
        d["note"] = _text(patch["note"], "Ghi chú", 200)
    if "keep" in patch:
        ident["keep"] = _text(patch["keep"], "Đặc điểm giữ xuyên suốt", 400, required=True)
    if "gender" in patch:
        noun, pronouns = _gender_fields(patch["gender"])
        ident["noun"] = noun
        ident["pronouns"] = pronouns
    _write_char(p, d)
    return get_char(cid, root)


def set_char_view(cid: str, view_key: str, src_path: Path, root=None) -> dict:
    root = _root(root)
    if view_key not in VIEWS:
        raise ValueError("Hướng ảnh không hợp lệ")
    p, d = _read_char(cid, root)
    fname = "face_front.png" if view_key == "front" else f"view_{view_key}.png"
    rel = f"chars/{cid}/identity/{fname}"
    dst = _inside(root / rel, root / "chars" / cid / "identity")
    _save_png(Path(src_path), dst)
    ident = d.setdefault("identity", {})
    views = ident.setdefault("views", {})
    if not isinstance(views, dict):
        views = {}
        ident["views"] = views
    views[view_key] = rel
    if view_key == "front":
        ident["face"] = rel
    _write_char(p, d)
    return get_char(cid, root)


def delete_char_view(cid: str, view_key: str, root=None) -> dict:
    root = _root(root)
    if view_key == "front":
        raise ValueError("Không thể xóa ảnh chính diện; hãy thay bằng ảnh mới.")
    if view_key not in VIEWS:
        raise ValueError("Hướng ảnh không hợp lệ")
    p, d = _read_char(cid, root)
    ident = d.setdefault("identity", {})
    views = ident.get("views")
    id_dir = root / "chars" / cid / "identity"
    target_rel = None
    if isinstance(views, dict) and view_key in views:
        target_rel = views.pop(view_key)
    else:
        target_rel = f"chars/{cid}/identity/view_{view_key}.png"
    if isinstance(target_rel, str) and target_rel.strip():
        try:
            fp = _inside(root / target_rel, id_dir)
            if fp.is_file():
                fp.unlink()
        except ValueError:
            raise ValueError("Đường dẫn ảnh không hợp lệ")
    _write_char(p, d)
    return get_char(cid, root)


def set_char_location(cid: str, loc_id: str, data: dict | None = None, ref_src: Path | None = None, root=None) -> dict:
    root = _root(root)
    lid = _key(loc_id, "bối cảnh")
    p, d = _read_char(cid, root)
    locs = d.setdefault("locations", {})
    if not isinstance(locs, dict):
        locs = {}
        d["locations"] = locs
    prev = locs.get(lid) if isinstance(locs.get(lid), dict) else {}
    rel = f"chars/{cid}/locations/{lid}.png"
    if ref_src is not None:
        dst = _inside(root / rel, root / "chars" / cid / "locations")
        _save_png(Path(ref_src), dst)
    elif not _safe_file_rel(prev.get("ref") or rel, root):
        raise ValueError("Cần chọn ảnh tham chiếu cho bối cảnh mới")
    ld = data if isinstance(data, dict) else {}
    prompt = _text(
        ld["prompt"] if "prompt" in ld else (prev.get("prompt") or "clean cozy indoor room, soft natural daylight"),
        "Mô tả bối cảnh",
        400,
    )
    comp = prev.get("compose") if isinstance(prev.get("compose"), dict) else {
        "room": "indoor room",
        "spot": "at the table",
        "surface": "tabletop",
        "light": "soft natural daylight",
    }
    if isinstance(ld.get("compose"), dict):
        comp = ld["compose"]
    locs[lid] = {"ref": rel if (root / rel).is_file() else (prev.get("ref") or rel), "prompt": prompt, "compose": comp}
    _write_char(p, d)
    return get_char(cid, root)
