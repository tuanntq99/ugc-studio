"""Danh mục model: quét máy, tải (có tiếp tục .part), lập kế hoạch gỡ và gỡ an toàn.
Không gửi gì cho Claude. Mọi đường xóa đều kiểm lại nằm dưới gốc trước khi xóa."""
import json
import os
import secrets
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import install_cfg, paths
from .jobs import JobError

OK_RATIO = 0.99
RESERVE = 2 * 2**30
TOKEN_TTL = 300
CHUNK = 1 << 20
NET_TIMEOUT = 30
COMFY_STATS = "http://127.0.0.1:8188/system_stats"


class ModelError(JobError):
    pass


class Cancelled(JobError):
    def __init__(self):
        super().__init__("cancelled", "Đã hủy.")


_tokens: dict[str, tuple[float, str, list[dict], str]] = {}
_tok_lock = threading.Lock()


def _disk_usage(p):
    return shutil.disk_usage(p)


# ---------- danh mục, gốc ----------

def load_catalog() -> dict:
    if getattr(sys, "frozen", False):
        f = Path(paths.RES_ROOT) / "ugc_studio" / "models_catalog.json"
    else:
        f = Path(__file__).with_name("models_catalog.json")
    return json.loads(f.read_text(encoding="utf-8"))


def _yaml_base_paths(yaml_file: Path) -> list[tuple[Path, bool]]:
    """Đọc tay extra_model_paths.yaml: mỗi khóa đầu dòng mở một mục; base_path/is_default thuộc mục đang mở."""
    try:
        text = yaml_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out, cur = [], None
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        if not line[0].isspace():
            if cur and cur[0]:
                out.append((cur[0], cur[1]))
            cur = [None, False]
            continue
        if cur is None:
            continue
        k, _, v = line.strip().partition(":")
        v = v.strip().strip("'\"")
        if k == "base_path" and v:
            p = Path(os.path.expandvars(os.path.expanduser(v)))
            if not p.is_absolute():
                p = Path(paths.COMFY_DIR) / p
            cur[0] = p
        elif k == "is_default":
            cur[1] = v.lower() == "true"
    if cur and cur[0]:
        out.append((cur[0], cur[1]))
    return out


def yaml_roots() -> list[Path]:
    return [p for p, _ in _yaml_base_paths(Path(paths.COMFY_DIR) / "extra_model_paths.yaml")]


def default_model_dir() -> Path:
    for p, d in _yaml_base_paths(Path(paths.COMFY_DIR) / "extra_model_paths.yaml"):
        if d:
            return p
    return Path(paths.COMFY_DIR) / "models"


def comfy_roots(model_dir) -> list[Path]:
    cand = ([Path(model_dir)] if model_dir else []) + yaml_roots() + [Path(paths.COMFY_DIR) / "models"]
    seen, out = set(), []
    for p in cand:
        key = os.path.normcase(os.path.abspath(p))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def hf_caches(extra=None) -> dict[str, Path]:
    if os.environ.get("HF_HUB_CACHE"):
        d = Path(os.environ["HF_HUB_CACHE"])
    elif os.environ.get("HF_HOME"):
        d = Path(os.environ["HF_HOME"]) / "hub"
    else:
        d = Path.home() / ".cache" / "huggingface" / "hub"
    la = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    out = {"default": d, "omnivoice": Path(la) / "OmniVoice" / "hf_cache"}
    if extra is None and install_cfg.get("hf_app_cache"):     # app đã tải model HF vào <models_dir>\hf
        extra = Path(install_cfg.resolved()["models_dir"]) / "hf"
    if extra is not None and os.path.normcase(os.path.abspath(extra)) != os.path.normcase(os.path.abspath(d)):
        out["app"] = Path(extra)
    return out


def _repo_dir(cache: Path, repo: str) -> Path:
    return cache / ("models--" + repo.replace("/", "--"))


def _target_dir(m: dict, model_dir, hf_extra=None) -> Path:
    if m.get("kind") == "comfy":
        return Path(model_dir) if model_dir else default_model_dir()
    if hf_extra is not None and not m.get("hf_cache"):
        return Path(hf_extra)
    return hf_caches()[m.get("hf_cache") or "default"]


def _size(p: Path) -> int:
    try:
        return p.stat().st_size if p.is_file() else -1
    except OSError:
        return -1


def _within(root: Path, p: Path) -> bool:
    try:
        r = os.path.realpath(root)
        q = os.path.realpath(p)
        return os.path.commonpath([os.path.normcase(r), os.path.normcase(q)]) == os.path.normcase(r) and \
            os.path.normcase(q) != os.path.normcase(r)
    except (ValueError, OSError):
        return False


def _safe_rel(rel: str) -> bool:
    if not rel or os.path.isabs(rel) or rel.startswith(("/", "\\")) or (len(rel) > 1 and rel[1] == ":"):
        return False
    return ".." not in Path(rel.replace("\\", "/")).parts


# ---------- quét ----------

def _comfy_files(m: dict, roots: list[Path]) -> list[dict]:
    out = []
    for f in m.get("files", []):
        found, have = None, 0
        if _safe_rel(f["rel"]):
            for r in roots:
                s = _size(r / f["rel"])
                if s >= OK_RATIO * f["bytes"]:
                    found, have = r / f["rel"], s
                    break
                if s > have:
                    have = s
        out.append({**f, "path": found, "have": have, "ok": found is not None})
    return out


def _hf_state(m: dict, hf_extra=None) -> tuple[Path | None, int, bool]:
    """(thư mục repo tìm thấy, bytes có, ở cache omnivoice?) — lấy snapshot lớn nhất trong mọi cache."""
    best, best_b, omni = None, 0, False
    for name, cache in hf_caches(hf_extra).items():
        rd = _repo_dir(cache, m["repo"])
        snaps = rd / "snapshots"
        if not snaps.is_dir():
            continue
        for sd in snaps.iterdir():
            if not sd.is_dir():
                continue
            total = 0
            for fp in sd.rglob("*"):
                try:
                    if fp.is_file():
                        total += fp.stat().st_size  # symlink blob → size thật
                except OSError:
                    pass
            if total > best_b or (best is None and total > 0):
                best, best_b, omni = rd, total, name == "omnivoice"
    return best, best_b, omni


def _free(p: Path, info) -> int | None:
    q = Path(p)
    while not q.exists() and q.parent != q:
        q = q.parent
    try:
        return _disk_usage(q).free
    except OSError:
        return None


def _entry(m: dict, model_dir, roots, installed_rel: set, info, downloads, hf_extra=None) -> dict:
    kind = m.get("kind")
    e = {k: m.get(k) for k in ("id", "group", "role", "rank", "name", "license", "commercial", "used_by", "note")}
    e["requires"] = m.get("requires", [])
    e.update(shared_note=None, reuses_voicestudio=False, dl=(downloads or {}).get(m["id"]))
    manage = bool(m.get("manage"))
    if kind == "cli":
        e.update(state="cli", have_bytes=0, total_bytes=0, missing_bytes=0, fits=True, fit_note=None,
                 downloadable=False, removable=False)
        return e
    if kind == "comfy":
        files = _comfy_files(m, roots)
        total = sum(f["bytes"] for f in files)
        have = sum(f["have"] for f in files)
        missing = sum(f["bytes"] - (f["have"] if not f["ok"] else f["bytes"]) for f in files if not f["ok"])
        all_ok = bool(files) and all(f["ok"] for f in files)
        urls_ok = all(f["ok"] or f.get("url") for f in files)
        shared = [f["rel"] for f in files if f["ok"] and f["rel"] in installed_rel]
        if shared:
            e["shared_note"] = "Dùng chung file với model khác: " + ", ".join(Path(s).name for s in shared)
    else:
        rd, have, omni = _hf_state(m, hf_extra)
        total = m.get("bytes") or 0
        all_ok = rd is not None and have > 0 and (not total or have >= OK_RATIO * total)
        missing = 0 if all_ok else max(total - have, 0)
        urls_ok = bool(m.get("rev"))
        e["reuses_voicestudio"] = bool(omni and all_ok)
        if omni:
            e["shared_note"] = "VoiceStudio cũng dùng"
    state = "installed" if all_ok else ("partial" if have > 0 else "missing")
    e.update(state=state, have_bytes=have, total_bytes=total, missing_bytes=missing)
    e["downloadable"] = manage and m.get("commercial") is not False and urls_ok and state != "installed"
    e["removable"] = manage and have > 0
    fits, note = True, None
    vram = m.get("vram_gb") or 0
    gpu = (info or {}).get("gpu") if info else None
    if vram > 0 and info is not None:
        if not gpu:
            fits, note = False, "Không thấy GPU NVIDIA"
        elif (gpu.get("vram_gb") or 0) < vram * 0.95:
            fits, note = False, f"Cần {vram} GB VRAM"
    if fits and missing:
        free = _free(_target_dir(m, model_dir, hf_extra), info)
        if free is not None and missing + RESERVE > free:
            fits, note = False, "Ổ đích không đủ chỗ trống"
    e.update(fits=fits, fit_note=note)
    return e


def scan(model_dir, info=None, downloads=None, hf_extra=None) -> dict:
    cat = load_catalog()
    roots = comfy_roots(model_dir)
    installed_rel: dict[str, set] = {}
    for m in cat["models"]:
        if m.get("kind") == "comfy":
            fs = _comfy_files(m, roots)
            if fs and all(f["ok"] for f in fs):
                for f in fs:
                    installed_rel.setdefault(f["rel"], set()).add(m["id"])
    out = []
    for m in cat["models"]:
        others = {r for r, ids in installed_rel.items() if ids - {m["id"]}}
        out.append(_entry(m, model_dir, roots, others, info, downloads, hf_extra))
    return {"groups": cat["groups"], "models": out}


def _find(mid: str) -> dict:
    for m in load_catalog()["models"]:
        if m["id"] == mid:
            return m
    raise ModelError("invalid", "Không có model này.")


# ---------- tải ----------

def _hf_listing(m: dict, opener) -> list[dict]:
    url = f"https://huggingface.co/api/models/{m['repo']}/tree/{m['rev']}?recursive=true"
    try:
        with opener(urllib.request.Request(url), timeout=NET_TIMEOUT) as r:
            items = json.loads(r.read().decode("utf-8"))
    except (urllib.error.URLError, OSError, ValueError):
        raise ModelError("network", "Không lấy được danh sách file từ Hugging Face.")
    out = []
    for it in items:
        if it.get("type") != "file" or not _safe_rel(it.get("path", "")):
            continue
        size = (it.get("lfs") or {}).get("size") or it.get("size") or 0
        out.append({"rel": it["path"], "bytes": int(size),
                    "url": f"https://huggingface.co/{m['repo']}/resolve/{m['rev']}/{it['path']}"})
    return out


def _plan(m: dict, model_dir, opener, hf_extra=None) -> tuple[Path, list[dict]]:
    if m.get("kind") == "comfy":
        root = _target_dir(m, model_dir)
        todo = []
        for f in _comfy_files(m, comfy_roots(model_dir)):
            if f["ok"]:
                continue
            if not f.get("url") or not _safe_rel(f["rel"]):
                raise ModelError("state", f"Chưa có nguồn tải cho {Path(f['rel']).name}.")
            todo.append({"dest": root / f["rel"], "bytes": f["bytes"], "url": f["url"]})
        return root, todo
    if not m.get("rev"):
        raise ModelError("state", "Model này không tải được.")
    root = _repo_dir(_target_dir(m, model_dir, hf_extra), m["repo"])
    snap = root / "snapshots" / m["rev"]
    todo = []
    for f in _hf_listing(m, opener):
        dest = snap / f["rel"]
        if f["bytes"] and _size(dest) == f["bytes"]:
            continue
        todo.append({"dest": dest, "bytes": f["bytes"], "url": f["url"]})
    return root, todo


def _fetch(item, root: Path, cancel, tick, opener):
    dest: Path = item["dest"]
    if not _within(root, dest):
        raise ModelError("invalid", "Đường dẫn file không hợp lệ.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    have = max(_size(part), 0)
    if item["bytes"] and have > item["bytes"]:
        part.unlink()
        have = 0
    tick(have)
    if not (item["bytes"] and have == item["bytes"]):
        req = urllib.request.Request(item["url"])
        if have:
            req.add_header("Range", f"bytes={have}-")
        try:
            r = opener(req, timeout=NET_TIMEOUT)
        except urllib.error.HTTPError as e:
            if e.code != 416:
                raise ModelError("network", f"Tải {dest.name} lỗi HTTP {e.code}.")
            r = None
        except (urllib.error.URLError, OSError):
            raise ModelError("network", f"Không tải được {dest.name}.")
        if r is not None:
            with r:
                mode = "ab"
                if have and getattr(r, "status", None) != 206:
                    tick(-have)
                    have, mode = 0, "wb"
                with open(part, mode) as fh:
                    while True:
                        if cancel.is_set():
                            raise Cancelled()
                        try:
                            buf = r.read(CHUNK)
                        except OSError:
                            raise ModelError("network", f"Mất kết nối khi tải {dest.name}.")
                        if not buf:
                            break
                        fh.write(buf)
                        tick(len(buf))
    got = _size(part)
    if item["bytes"] and got != item["bytes"]:
        try:
            part.unlink()
        except OSError:
            pass
        raise ModelError("network", f"{dest.name} tải về sai dung lượng.")
    os.replace(part, dest)


def download(mid, model_dir, cancel: threading.Event, on_progress, *, opener=urllib.request.urlopen, hf_extra=None):
    m = _find(mid)
    if not m.get("manage") or m.get("commercial") is False or m.get("kind") == "cli":
        raise ModelError("state", "Model này không tải được.")
    root, todo = _plan(m, model_dir, opener, hf_extra)
    total = sum(t["bytes"] for t in todo)
    have0 = sum(max(_size(t["dest"].with_name(t["dest"].name + ".part")), 0) for t in todo)
    free = _free(root, None)
    if free is not None and total - have0 + RESERVE > free:
        raise ModelError("disk", "Ổ đích không đủ chỗ trống.")
    st = {"done": 0, "t0": time.monotonic(), "base": None}

    def tick(n):
        st["done"] += n
        if st["base"] is None:
            st["base"] = st["done"]
        dt = time.monotonic() - st["t0"]
        bps = (st["done"] - st["base"]) / dt if dt > 0.5 else 0.0
        on_progress(st["done"], total, bps)

    for item in todo:
        if cancel.is_set():
            raise Cancelled()
        before = st["done"]
        _fetch(item, root, cancel, lambda n, b=before: tick(n), opener)
    if m.get("kind") == "hf":
        (root / "refs").mkdir(parents=True, exist_ok=True)
        (root / "refs" / "main").write_text(m["rev"], encoding="utf-8")
    on_progress(total, total, 0.0)
    return {"ok": True, "bytes": total, "files": len(todo)}


# ---------- gỡ ----------

def _comfy_running() -> bool:
    try:
        with urllib.request.urlopen(COMFY_STATS, timeout=1):
            return True
    except Exception:
        return False


def remove_plan(mid, model_dir, *, comfy_running=_comfy_running) -> dict:
    m = _find(mid)
    if not m.get("manage"):
        raise ModelError("state", "Model này không gỡ được.")
    files, keep, warn = [], [], []
    if m.get("kind") == "comfy":
        if comfy_running():
            raise ModelError("state", "Tắt ComfyUI trước khi gỡ")
        roots = comfy_roots(model_dir)
        need = {}
        for o in load_catalog()["models"]:
            if o["id"] == mid or o.get("kind") != "comfy":
                continue
            fs = _comfy_files(o, roots)
            if fs and all(f["ok"] for f in fs):
                for f in fs:
                    need.setdefault(f["rel"], o["name"])
        for f in m.get("files", []):
            if not _safe_rel(f["rel"]):
                continue
            for r in roots:
                for p in (r / f["rel"], r / (f["rel"] + ".part")):
                    if _size(p) < 0 or not _within(r, p):
                        continue
                    if f["rel"] in need and not p.name.endswith(".part"):
                        keep.append({"path": str(p), "reason": f"{need[f['rel']]} đang dùng"})
                    else:
                        files.append({"path": str(p), "bytes": _size(p), "root": str(r)})
    else:
        for name, cache in hf_caches().items():
            rd = _repo_dir(cache, m["repo"])
            if rd.is_dir() and _within(cache, rd):
                size = 0
                for fp in rd.rglob("*"):
                    try:
                        if fp.is_file() and not fp.is_symlink():
                            size += fp.stat().st_size
                    except OSError:
                        pass
                files.append({"path": str(rd), "bytes": size, "root": str(cache), "tree": True})
                if name == "omnivoice":
                    warn.append("VoiceStudio cũng dùng")
    token = secrets.token_urlsafe(16)
    with _tok_lock:
        now = time.monotonic()
        for k in [k for k, v in _tokens.items() if v[0] < now]:
            del _tokens[k]
        _tokens[token] = (now + TOKEN_TTL, mid, files, m.get("kind"))
    return {"token": token, "files": [{"path": f["path"], "bytes": f["bytes"]} for f in files],
            "keep": keep, "total_bytes": sum(f["bytes"] for f in files), "warn": warn}


def remove(mid, token) -> dict:
    with _tok_lock:
        t = _tokens.pop(token, None) if isinstance(token, str) else None
    if not t or t[0] < time.monotonic() or t[1] != mid:
        raise ModelError("state", "Phiên xác nhận gỡ đã hết hạn, mở lại hộp gỡ.")
    removed = n = 0
    for f in t[2]:
        p, root = Path(f["path"]), Path(f["root"])
        if not _within(root, p):
            raise ModelError("invalid", "Đường dẫn nằm ngoài thư mục model, đã dừng.")
        try:
            if f.get("tree"):
                if p.is_symlink() or not p.is_dir():
                    raise ModelError("invalid", "Thư mục model không hợp lệ, đã dừng.")
                shutil.rmtree(p)
            else:
                if p.is_symlink():
                    raise ModelError("invalid", "File là liên kết, không gỡ.")
                os.remove(p)
        except FileNotFoundError:
            continue
        except OSError:
            raise ModelError("state", f"Không xóa được {p.name} (đang được mở?).")
        removed += f["bytes"]
        n += 1
    return {"removed_bytes": removed, "removed": n}
