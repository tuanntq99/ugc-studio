"""Dữ liệu mặc định đóng gói kèm app (ugc_studio/defaults/), chép vào DATA_ROOT khi thiếu.

Máy mới không có actions/catalog.json, actions/poses.json nên bước kịch bản và pipeline hỏng.
Chỉ chép file chưa có; không bao giờ ghi đè file người dùng đã có hoặc đã sửa.
"""
import shutil
from pathlib import Path

from . import paths


def _src() -> Path:
    return Path(paths.RES_ROOT) / "ugc_studio" / "defaults"


def seed(data_root=None) -> list[str]:
    """-> danh sách file (đường dẫn tương đối, dấu /) vừa chép vào data_root."""
    src, dst = _src(), Path(data_root or paths.DATA_ROOT)
    added = []
    for f in sorted(p for p in src.rglob("*") if p.is_file() and p.suffix in (".json", ".ogg")):
        rel = f.relative_to(src)
        out = dst / rel
        if out.exists():
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, out)
        added.append(rel.as_posix())
    return added
