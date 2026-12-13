"""Ghi file dữ liệu an toàn: ghi nguyên tử, backup, không ghi đè khi chưa cho phép."""
import json
import os
import re
import tempfile
import unicodedata
from datetime import datetime
from pathlib import Path

from . import paths


class ExistsError(Exception):
    """File đích đã tồn tại và không cho ghi đè."""


def atomic_write_json(path: Path, data) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def backup(path: Path) -> Path | None:
    path = Path(path)
    if not path.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = path.name[: -len(path.suffix)] if path.suffix else path.name
    dest = path.with_name(f"{base}.{stamp}.bak{path.suffix}")
    n = 1
    while dest.exists():
        n += 1
        dest = path.with_name(f"{base}.{stamp}-{n}.bak{path.suffix}")
    dest.write_bytes(path.read_bytes())
    return dest


def _save(target: Path, data, overwrite: bool) -> Path:
    if target.exists():
        if not overwrite:
            raise ExistsError(str(target))
        backup(target)
    atomic_write_json(target, data)
    return target


def save_product(pid: str, product: dict, *, overwrite: bool) -> Path:
    return _save(paths.DATA_ROOT / "products" / pid / "product.json", product, overwrite)


def save_shots(vid: str, shots: dict, *, overwrite: bool) -> Path:
    return _save(paths.DATA_ROOT / "videos" / vid / "shots.json", shots, overwrite)


def slugify(name: str) -> str:
    s = name.replace("đ", "d").replace("Đ", "D")
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def suggest_vid(product_id: str, total_s: float) -> str:
    n = 1
    while True:
        vid = f"{product_id}-{round(total_s)}s-{n:02d}"
        if not (paths.DATA_ROOT / "videos" / vid).exists():
            return vid
        n += 1
