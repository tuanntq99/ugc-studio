"""Bước ② Asset: kiểm ảnh đầu vào, chép sang thư mục trung tính, khoanh sản phẩm (OWLv2), cắt, đệm vuông trắng."""
import json
import os
import subprocess
import threading
import uuid
from pathlib import Path

from PIL import Image, ImageOps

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


def size_warning(box: list[int]) -> str | None:
    w, h = box[2] - box[0], box[3] - box[1]
    if min(w, h) < MIN_SIDE:
        return (f"Sản phẩm trong ảnh chỉ {w}x{h} px (cạnh ngắn dưới {MIN_SIDE} px), "
                "có thể bị mờ khi dựng. Nên chụp gần hơn hoặc dùng ảnh gốc lớn hơn.")
    return None
