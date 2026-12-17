"""Thống kê dung lượng DATA_ROOT / APP_TMP và dọn các file .bak cũ an toàn."""
import re
import time
from pathlib import Path

from . import paths

BACKUP_RE = re.compile(r"\.bak(?:\.[^.]+)?$", re.I)
BUCKETS = ("videos", "chars", "products", "patterns")


def _scan_dir(p: Path) -> tuple[int, int]:
    if not p.is_dir():
        return 0, 0
    total_bytes, files = 0, 0
    for f in p.rglob("*"):
        if f.is_file():
            try:
                total_bytes += f.stat().st_size
                files += 1
            except OSError:
                pass
    return total_bytes, files


def _rel(p: Path, root: Path) -> str:
    return p.resolve().relative_to(root.resolve()).as_posix()


def storage_summary(root=None, tmp_root=None, *, bak_days: int = 7) -> dict:
    """Trả thống kê dung lượng từng nhóm và danh sách file .bak (đường dẫn tương đối)."""
    if int(bak_days) < 1:
        raise ValueError("Số ngày giữ sao lưu phải >= 1")
    root = Path(root) if root is not None else paths.DATA_ROOT
    tmp_dir = Path(tmp_root) if tmp_root is not None else paths.APP_TMP
    cutoff = time.time() - int(bak_days) * 86400

    buckets = {}
    total_bytes = 0
    for b in BUCKETS:
        sz, cnt = _scan_dir(root / b)
        buckets[b] = {"bytes": sz, "files": cnt}
        total_bytes += sz
    tmp_sz, tmp_cnt = _scan_dir(tmp_dir)
    buckets["tmp"] = {"bytes": tmp_sz, "files": tmp_cnt}

    bak_count, bak_bytes = 0, 0
    old_files, old_bytes = [], 0
    if root.is_dir():
        for f in sorted(root.rglob("*")):
            if not f.is_file() or not BACKUP_RE.search(f.name):
                continue
            try:
                st = f.stat()
            except OSError:
                continue
            bak_count += 1
            bak_bytes += st.st_size
            if st.st_mtime < cutoff:
                old_files.append(_rel(f, root))
                old_bytes += st.st_size

    return {
        "buckets": buckets,
        "total_bytes": total_bytes + tmp_sz,
        "bak_count": bak_count,
        "bak_bytes": bak_bytes,
        "old_bak_days": int(bak_days),
        "old_bak_count": len(old_files),
        "old_bak_bytes": old_bytes,
        "old_bak_files": old_files[:100],
    }


def cleanup_old_backups(root=None, *, days: int = 7) -> dict:
    """Chỉ xóa các file khớp .bak thật sự nằm trong DATA_ROOT và cũ hơn `days` ngày."""
    days = int(days)
    if days < 1:
        raise ValueError("Chỉ cho phép dọn file .bak cũ ít nhất 1 ngày")
    root = Path(root) if root is not None else paths.DATA_ROOT
    root_res = root.resolve()
    cutoff = time.time() - days * 86400
    removed, freed = [], 0
    if not root_res.is_dir():
        return {"removed": removed, "freed_bytes": 0}
    for f in sorted(root_res.rglob("*")):
        if not f.is_file() or not BACKUP_RE.search(f.name):
            continue
        try:
            rf = f.resolve()
            rf.relative_to(root_res)
            st = rf.stat()
            if st.st_mtime < cutoff:
                sz = st.st_size
                rel = rf.relative_to(root_res).as_posix()
                rf.unlink()
                removed.append(rel)
                freed += sz
        except (OSError, ValueError):
            continue
    return {"removed": removed, "freed_bytes": freed}

