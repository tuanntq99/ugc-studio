"""Dò máy cho màn Cài đặt lần đầu: gợi ý chỗ cài, cảnh báo, ComfyUI, giấy phép.

Hàm thuần: nhận thông số máy (`hw.probe()`) và object_info qua tham số, không gọi mạng, không ghi file.
Chỉ có phần dò ComfyUI là kiểm tra đường dẫn tồn tại.
"""
import math
import os
import re
import string
import sys
from pathlib import Path
from urllib.parse import urlparse

from . import install_cfg, paths

GROUPS = ("models", "runtime", "data", "tmp")
NEED_GB = {"models": 62, "runtime": 11, "data": 5, "tmp": 10}
MODELS_MIN_FREE_GB = 80
C_LOW_GB = 40
MIN_VRAM_GB = 8
REC_RAM_GB = 32
MIN_DRIVER = (570, 65)   # driver NVIDIA hỗ trợ CUDA 12.8 trên Windows
COMFY_MIN_VERSION = "0.47.0"
# Spec §4: model bắt buộc cho đường render chính; tùy chọn chỉ tải khi người dùng chọn thêm. Mọi model khác (vd wan22_ti2v_5b) không lên kế hoạch.
REQUIRED_MODELS = ("qwen_image_edit_2511", "wan21_i2v_14b", "infinitetalk", "voxcpm2", "whisper_small", "owlv2",
                   "face_yunet_sface")
OPTIONAL_MODELS = {"z_image_turbo", "whisper_large_v3"}
PIPELINE_NODE_FILES = ("gen_talk.py", "gen_action.py", "gen_compose.py", "fix_label.py")

REASONS = {
    "models": "Mỗi lần render nạp 20–30 GB model vào RAM. NVMe mất khoảng 10–20 s, HDD có thể mất vài phút; "
              "ComfyUI dỡ model khi rảnh nên lần nào cũng nạp lại",
    "runtime": "Hàng chục nghìn file nhỏ; HDD làm app và thư viện nạp rất chậm",
    "data": "Không cần nhanh; tách khỏi C để cài lại Windows không mất dữ liệu",
    "tmp": "Đọc ghi nhiều khi render",
}

_RANK = {"NVMe": 0, "SSD": 1, "HDD": 2}


def _disks(info) -> list[dict]:
    return [d for d in (info or {}).get("disks") or [] if isinstance(d, dict) and d.get("letter")]


def _letter(d) -> str:
    return str(d["letter"]).upper()


def _free(d) -> float:
    return float(d.get("free_gb") or 0)


def _fast(d) -> bool:
    return d.get("kind") in ("NVMe", "SSD")


def suggest(info: dict, *, folder="UGCStudio") -> dict[str, str]:
    disks = _disks(info)
    if not disks:
        return {}
    # models: NVMe còn >= 80 GB (trống nhiều nhất), không có thì SSD, rồi HDD
    models = None
    for kind in ("NVMe", "SSD", "HDD"):
        pool = [d for d in disks if d.get("kind") == kind and _free(d) >= MODELS_MIN_FREE_GB]
        if pool:
            models = max(pool, key=_free)
            break
    if models is None:
        models = max(disks, key=lambda d: (-_RANK.get(d.get("kind"), 3), _free(d)))
    c = next((d for d in disks if _letter(d) == "C"), None)
    if c is not None and _fast(c):
        runtime = c
    else:
        runtime = next((d for d in disks if d.get("kind") == "SSD"), None) or next((d for d in disks if d.get("kind") == "NVMe"), None) \
            or c or disks[0]
    others = [d for d in disks if _letter(d) != "C"]
    data = max(others, key=_free) if others else (c or disks[0])
    pick = {"models": models, "runtime": runtime, "data": data, "tmp": models}
    return {g: f"{_letter(pick[g])}:\\{folder}\\{g}" for g in GROUPS}


def _drive_of(p: str) -> str:
    m = re.match(r"^([A-Za-z]):", str(p).strip())
    return m.group(1).upper() if m else ""


def _fmt_gb(n: float) -> str:
    return str(int(math.ceil(n - 1e-9)))


def warnings(choice: dict[str, str], info: dict) -> list[dict]:
    out: list[dict] = []
    by_letter = {_letter(d): d for d in _disks(info)}
    groups = [g for g in GROUPS if choice.get(g)]
    per_drive: dict[str, list[str]] = {}
    for g in groups:
        per_drive.setdefault(_drive_of(choice[g]), []).append(g)

    for letter, gs in per_drive.items():
        d = by_letter.get(letter)
        if d is None:
            continue
        need = sum(NEED_GB[g] for g in gs)
        free = _free(d)
        if free < need:
            out.append({"group": gs[0], "groups": list(gs), "level": "block", "code": "space",
                        "text": f"Ổ {letter} còn {free:g} GB, cần {need} GB cho {', '.join(gs)}: thiếu {_fmt_gb(need - free)} GB."})
        if letter == "C" and free - need < C_LOW_GB:
            out.append({"group": gs[0], "level": "warn", "code": "c_low",
                        "text": f"Ổ C chỉ còn khoảng {max(free - need, 0):.0f} GB sau khi cài (nên giữ từ {C_LOW_GB} GB để bộ nhớ ảo không lỗi)."})

    for g in groups:
        p = choice[g]
        if "onedrive" in p.lower():
            out.append({"group": g, "level": "warn", "code": "onedrive",
                        "text": "Đường dẫn nằm trong OneDrive: file lớn sẽ bị đồng bộ và có thể chậm hoặc lỗi."})
        if not p.isascii() or " " in p:
            out.append({"group": g, "level": "warn", "code": "non_ascii",
                        "text": "Đường dẫn có dấu, ký tự ngoài ASCII hoặc khoảng trắng: một số công cụ có thể lỗi."})
        if g in ("models", "tmp"):
            d = by_letter.get(_drive_of(p))
            if d is not None and d.get("kind") == "HDD":
                out.append({"group": g, "level": "warn", "code": "slow_disk",
                            "text": "Ổ này là HDD: nạp model có thể mất vài phút mỗi lần render."})
    return out


def _driver_tuple(v) -> tuple[int, ...] | None:
    try:
        return tuple(int(x) for x in str(v).strip().split(".")[:2])
    except ValueError:
        return None


def check_hw(info: dict) -> list[dict]:
    info = info or {}
    out = []
    gpu = info.get("gpu")
    if not gpu:
        out.append({"group": "gpu", "level": "block", "code": "no_gpu",
                    "text": "Không tìm thấy GPU NVIDIA. Máy này không render được."})
    else:
        vram = gpu.get("vram_gb")
        if vram is None or vram < MIN_VRAM_GB:
            out.append({"group": "gpu", "level": "block", "code": "vram",
                        "text": f"GPU chỉ có {vram if vram is not None else '?'} GB VRAM (cần từ {MIN_VRAM_GB} GB). Máy này không render được."})
        drv = _driver_tuple(gpu.get("driver"))
        if drv is not None and drv < MIN_DRIVER:
            out.append({"group": "driver", "level": "warn", "code": "driver",
                        "text": f"Driver NVIDIA {gpu.get('driver')} cũ hơn mức hỗ trợ CUDA 12.8 ({MIN_DRIVER[0]}.{MIN_DRIVER[1]}). Nên cập nhật driver."})
    ram = info.get("ram_gb")
    if ram is not None and ram < REC_RAM_GB * 0.95:
        out.append({"group": "ram", "level": "warn", "code": "ram",
                    "text": f"RAM {ram:g} GB, khuyến nghị {REC_RAM_GB} GB: render có thể chậm hoặc lỗi bộ nhớ."})
    return out


# ---- ComfyUI ----

def _env_dirs() -> list[Path]:
    out = []
    for k in ("LOCALAPPDATA", "USERPROFILE"):
        v = os.environ.get(k)
        if v:
            out.append(Path(v))
    return out


def comfy_candidates(drives=None) -> list[Path]:
    """Các thư mục ComfyUI có thể có (chỉ kiểm tồn tại, không mạng, không ghi). Thứ tự = độ ưu tiên."""
    cands: list[Path] = []
    if os.environ.get("COMFY_DIR"):
        cands.append(Path(os.environ["COMFY_DIR"]))
    if install_cfg.load().get("comfy_dir"):
        cands.append(Path(install_cfg.load()["comfy_dir"]))
    cands += [Path("C:/ComfyUI"), Path("D:/AI/ComfyUI")]
    local, home = os.environ.get("LOCALAPPDATA"), os.environ.get("USERPROFILE")
    if local:
        cands.append(Path(local) / "Programs" / "ComfyUI")
    if home:
        cands.append(Path(home) / "Documents" / "ComfyUI")
    for letter in (string.ascii_uppercase if drives is None else drives):
        cands.append(Path(f"{letter}:/ComfyUI_windows_portable/ComfyUI"))
    seen, out = set(), []
    for p in cands:
        key = os.path.normcase(os.path.normpath(str(p)))
        if key in seen:
            continue
        seen.add(key)
        if p.is_dir():
            out.append(p)
    return out


def comfy_version(d: Path) -> str | None:
    try:
        text = (Path(d) / "comfyui_version.py").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    m = re.search(r"""__version__\s*=\s*['"]([^'"]+)['"]""", text)
    return m.group(1) if m else None


def _vtuple(v: str | None) -> tuple[int, ...] | None:
    if not v:
        return None
    nums = re.findall(r"\d+", v.split("+")[0].split("-")[0])
    return tuple(int(n) for n in nums[:4]) or None


def pipeline_dir() -> Path:
    # Nguồn để dò node là bản đóng gói trong exe (RES_ROOT) hoặc trong repo; runtime thật khi render là paths.SCRIPTS (bản đã chép).
    if getattr(sys, "frozen", False):
        return Path(paths.RES_ROOT) / "pipeline"
    return Path(__file__).resolve().parents[1] / "pipeline"


_NODE_RE = re.compile(r"""["']class_type["']\s*:\s*["']([A-Za-z0-9_]+)["']""")


def required_nodes(pipeline_dir: Path) -> set[str]:
    """Node ComfyUI mà đường render chính dùng (gen_talk, gen_action, gen_compose, fix_label). Không gồm FramePack."""
    nodes: set[str] = set()
    for name in PIPELINE_NODE_FILES:
        try:
            nodes |= set(_NODE_RE.findall((Path(pipeline_dir) / name).read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return nodes


def _same_dir(a, b) -> bool:
    n = lambda x: os.path.normcase(os.path.normpath(str(x)))
    return n(a) == n(b)


def comfy_compat(d: Path, *, object_info: dict | None, min_version=COMFY_MIN_VERSION, pipeline: Path | None = None) -> dict:
    pdir = Path(pipeline) if pipeline else pipeline_dir()
    version = comfy_version(d)
    vt, mt = _vtuple(version), _vtuple(min_version)
    too_old = vt is None or vt < mt
    missing = sorted(required_nodes(pdir) - set(object_info)) if object_info is not None else []
    cfg = install_cfg.get("comfy_dir")
    flag = str(install_cfg.get("comfy_owned") or "").strip().lower() in ("1", "true", "yes")
    owned = bool(flag and cfg and _same_dir(cfg, d))
    update_to = None
    if owned:
        try:
            import json
            lock = json.loads((pdir / "comfy.lock").read_text(encoding="utf-8")).get("version")
        except (OSError, ValueError):
            lock = None
        lt = _vtuple(lock)
        if lt and (vt is None or vt < lt):
            update_to = lock
    return {"version": version, "ok": not too_old and not missing, "missing_nodes": missing,
            "too_old": too_old, "owned": owned, "update_to": update_to}


# ---- Giấy phép ----

def _row_gb(m: dict) -> float:
    total = sum(f.get("bytes") or 0 for f in m.get("files") or []) or (m.get("bytes") or 0)
    return round(total / 2**30, 1)


def _row_host(m: dict) -> str:
    for f in m.get("files") or []:
        if f.get("url"):
            return urlparse(f["url"]).hostname or ""
    return "huggingface.co" if m.get("kind") == "hf" else ""


def licenses(catalog: dict, extras: set[str]) -> list[dict]:
    """Dòng giấy phép cho bước 3. Mục tùy chọn (z_image_turbo, whisper_large_v3) luôn có mặt (optional=True);
    `selected` = id nằm trong `extras`. Dòng không tùy chọn luôn selected=True."""
    rows = []
    for m in catalog.get("models", []):
        mid = m["id"]
        if mid == "omnivoice":
            rows.append({"id": mid, "name": m["name"], "gb": 0, "host": "", "license": "Không dùng (CC-BY-NC)",
                         "commercial": "no", "optional": False, "selected": False})
            continue
        if not m.get("manage") or (mid not in REQUIRED_MODELS and mid not in OPTIONAL_MODELS):
            continue
        optional = mid in OPTIONAL_MODELS
        c = m.get("commercial")
        rows.append({"id": mid, "name": m["name"], "gb": _row_gb(m), "host": _row_host(m), "license": m.get("license", ""),
                     "commercial": "yes" if c is True else "no" if c is False else "check", "optional": optional,
                     "selected": (mid in extras) if optional else True})
    return rows
