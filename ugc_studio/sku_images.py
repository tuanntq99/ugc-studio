"""Bước ② Asset: kiểm ảnh đầu vào, chép sang thư mục trung tính, khoanh sản phẩm (OWLv2), cắt, tách nền, đệm vuông trắng."""
from collections import deque
import json
import math
import os
from statistics import median
import shutil
import subprocess
import threading
import uuid
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps

from . import paths

MAX_FILES = 10
MAX_BYTES = 20 * 1024 * 1024
MIN_SIDE = 600
_EXT = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
DETECT_TIMEOUT_S = 300            # lần đầu nạp OWLv2 từ ổ cứng có thể quá 60 s
_detect_lock = threading.Lock()   # mỗi lần một tiến trình: chạy chồng nhau thì hết RAM (MemoryError)


def _check(p: Path) -> tuple[str | None, str | None]:
    """(định dạng, lý do từ chối)."""
    p = Path(p)
    try:
        if p.stat().st_size > MAX_BYTES:
            return None, f"{p.name}: lớn hơn 20 MB"
    except OSError:
        return None, f"{p.name}: không mở được"
    try:
        with Image.open(p) as im:
            fmt = im.format
            im.verify()
    except Exception:
        return None, f"{p.name}: không mở được (không phải ảnh hợp lệ)"
    if fmt not in _EXT:
        return None, f"{p.name}: chỉ nhận ảnh jpg, png hoặc webp"
    return fmt, None


def validate_images(paths_: list[Path]) -> tuple[list[Path], list[str]]:
    ok: list[Path] = []
    bad: list[str] = []
    for p in paths_:
        p = Path(p)
        if len(ok) >= MAX_FILES:
            bad.append(f"{p.name}: vượt quá {MAX_FILES} ảnh")
            continue
        fmt, why = _check(p)
        if why:
            bad.append(why)
        else:
            ok.append(p)
    return ok, bad


def prepare_inputs(paths_: list[Path]) -> list[Path]:
    """Chép sang APP_TMP/<job>/input_<n>.<ext>; không giữ tên gốc (spec §8.5); xóa EXIF/GPS."""
    job = paths.APP_TMP / uuid.uuid4().hex[:8]
    job.mkdir(parents=True, exist_ok=True)
    out = []
    for n, p in enumerate(paths_, 1):
        with Image.open(p) as im:
            ext = _EXT[im.format]
            fmt = im.format
            # Xoay pixel theo EXIF Orientation trước, rồi mới xóa EXIF/GPS (ảnh dọc không bị nằm ngang)
            im = ImageOps.exif_transpose(im)
            im.info.clear()
        dst = job / f"input_{n}.{ext}"
        if fmt == "JPEG":
            im.save(dst, "JPEG", exif=b"", quality=95, subsampling=0)
        else:  # PNG, WEBP
            im.save(dst, fmt)
        out.append(dst)
    return out


def detect(image: Path, *, runner=subprocess.run) -> list[dict]:
    cmd = [str(paths.COMFY_PY), str(paths.SCRIPTS / "detect_items.py"), "--image", str(image)]
    env = {**os.environ, "HF_HUB_OFFLINE": "1"}
    with _detect_lock:
        r = runner(cmd, capture_output=True, text=True, encoding="utf-8", timeout=DETECT_TIMEOUT_S, env=env,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError("detect_items lỗi: " + (r.stderr or "")[-500:])
    return json.loads(r.stdout)


def crop_sku(image: Path, box: list[int], out: Path) -> Path:
    with Image.open(image) as im:
        im.convert("RGB").crop(tuple(int(v) for v in box)).save(out, "PNG")
    return Path(out)


def pad_square(src: Path, out: Path) -> Path:
    with Image.open(src) as im:
        im = im.convert("RGB")
        side = max(im.size)
        canvas = Image.new("RGB", (side, side), (255, 255, 255))
        canvas.paste(im, ((side - im.width) // 2, (side - im.height) // 2))
        canvas.save(out, "PNG")
    return Path(out)


def clean_background(src: Path, out: Path, *, tol: int = 34) -> dict:
    """Tách nền đồng màu từ 4 cạnh (flood-fill), ghép lên nền trắng; nền rối/chiếm quá mức thì giữ nguyên."""
    src, out = Path(src), Path(out)
    with Image.open(src) as orig:
        rgb = orig.convert("RGB")
    W, H = rgb.size
    if W < 8 or H < 8:
        shutil.copy2(src, out)
        return {"cleaned": False, "removed_ratio": 0.0}

    work = rgb
    scale = 480 / max(W, H)
    if scale < 1.0:
        work = rgb.resize((max(8, round(W * scale)), max(8, round(H * scale))), Image.BILINEAR)
    w, h = work.size
    px = work.load()

    border = []
    for x in range(w):
        border.append(px[x, 0])
        border.append(px[x, h - 1])
    for y in range(1, h - 1):
        border.append(px[0, y])
        border.append(px[w - 1, y])

    bg = (int(median(c[0] for c in border)), int(median(c[1] for c in border)), int(median(c[2] for c in border)))
    tol2 = tol * tol
    step_tol2 = int((tol * 1.15) ** 2)

    def _d2(c1, c2):
        dr, dg, db = c1[0] - c2[0], c1[1] - c2[1], c1[2] - c2[2]
        return dr * dr + dg * dg + db * db

    uniform = sum(1 for c in border if _d2(c, bg) <= tol2) / len(border)
    if uniform < 0.35:
        shutil.copy2(src, out)
        return {"cleaned": False, "removed_ratio": 0.0}

    visited = bytearray(w * h)
    q = deque()
    for x in range(w):
        for y in (0, h - 1):
            idx = y * w + x
            if not visited[idx] and _d2(px[x, y], bg) <= tol2:
                visited[idx] = 1
                q.append((x, y))
    for y in range(1, h - 1):
        for x in (0, w - 1):
            idx = y * w + x
            if not visited[idx] and _d2(px[x, y], bg) <= tol2:
                visited[idx] = 1
                q.append((x, y))

    removed = 0
    while q:
        cx, cy = q.popleft()
        removed += 1
        for nx, ny in ((cx - 1, cy), (cx + 1, cy), (cx, cy - 1), (cx, cy + 1)):
            if 0 <= nx < w and 0 <= ny < h:
                idx = ny * w + nx
                if not visited[idx] and _d2(px[nx, ny], bg) <= step_tol2:
                    visited[idx] = 1
                    q.append((nx, ny))

    ratio = removed / (w * h)
    if ratio < 0.02 or ratio > 0.88:
        shutil.copy2(src, out)
        return {"cleaned": False, "removed_ratio": round(ratio, 3)}

    mask_small = Image.frombytes("L", (w, h), bytes(0 if b else 255 for b in visited))
    mask = mask_small.resize((W, H), Image.BILINEAR) if (w, h) != (W, H) else mask_small
    mask = mask.filter(ImageFilter.GaussianBlur(0.8))
    canvas = Image.new("RGB", (W, H), (255, 255, 255))
    canvas.paste(rgb, (0, 0), mask)
    canvas.save(out, "PNG")
    return {"cleaned": True, "removed_ratio": round(ratio, 3)}


def size_warning(box: list[int]) -> str | None:
    w, h = box[2] - box[0], box[3] - box[1]
    if min(w, h) < MIN_SIDE:
        return (f"Sản phẩm trong ảnh chỉ {w}x{h} px (cạnh ngắn dưới {MIN_SIDE} px), "
                "có thể bị mờ khi dựng. Nên chụp gần hơn hoặc dùng ảnh gốc lớn hơn.")
    return None
