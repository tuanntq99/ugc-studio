"""Hàng đợi cài đặt lần đầu: uv, ffmpeg, pipeline, venv, ComfyUI, yaml, model.

Có tạm dừng, tiếp tục, thử lại; trạng thái ghi ra file sau mỗi lần đổi trạng thái một dòng nên tắt app giữa chừng
mở lại vẫn làm tiếp (dòng đã Xong không chạy lại, file đang tải dở tiếp tục từ .part bằng Range).

Quy tắc: không xóa, không ghi đè thứ có sẵn của người dùng. ComfyUI không do app cài là chỉ-đọc.
`opener` (tải URL) và `run` (chạy lệnh con) được tiêm vào để test không chạm mạng hay cài thật.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from . import install_cfg, models, paths, setup_detect
from .jobs import JobError

ALLOWED_HOSTS = ("huggingface.co", "cdn-lfs.huggingface.co", "cas-bridge.xethub.hf.co", "github.com",
                 "objects.githubusercontent.com", "codeload.github.com", "www.gyan.dev", "astral.sh",
                 "download.pytorch.org", "pypi.org", "files.pythonhosted.org", "release-assets.githubusercontent.com")
HF_SUFFIX = ".hf.co"        # CDN của Hugging Face đổi subdomain theo vùng (us.aws.cdn.hf.co...)
UV_VERSION = "0.13.6"
UV_URL = f"https://github.com/astral-sh/uv/releases/download/{UV_VERSION}/uv-x86_64-pc-windows-msvc.zip"
FFMPEG_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
MAX_PARALLEL = 2
PY_VERSION = "3.11"
VENV_GB = {"pipeline": 0.5, "voice": 5.0, "ocr": 1.5}
VENV_KEYS = {"pipeline": ("pipeline_py",), "voice": ("vox_py", "whisper_py"), "ocr": ("ocr_py",)}
YAML_FOLDERS = ("checkpoints", "diffusion_models", "text_encoders", "vae", "loras", "clip_vision")
_SECRET_RE = re.compile(r"sk-ant-[A-Za-z0-9_\-]*")


class SetupError(JobError):
    def __init__(self, kind: str, message: str | None = None):
        super().__init__(kind, message or kind)


def _check_url(url: str) -> None:
    u = urlparse(str(url))
    host = (u.hostname or "").lower()
    if u.scheme != "https" or not (host in ALLOWED_HOSTS or host.endswith(HF_SUFFIX)):
        raise SetupError("host", f"Địa chỉ tải không nằm trong danh sách cho phép: {u.hostname or url}")


def _guard(opener):
    """Bọc opener: kiểm URL yêu cầu và URL cuối sau chuyển hướng (resp.geturl())."""
    def f(req, timeout=None):
        _check_url(getattr(req, "full_url", req))
        r = opener(req, timeout=timeout)
        final = getattr(r, "geturl", None)
        if callable(final):
            try:
                _check_url(final())
            except SetupError:
                try:
                    r.close()
                except Exception:
                    pass
                raise
        return r
    return f


def _scrub(text: str) -> str:
    text = str(text)
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        text = text.replace(key, "***")
    return _SECRET_RE.sub("***", text)


def _default_run(cmd, *, cwd=None, env=None, log=None) -> int:
    env = dict(env if env is not None else os.environ)
    env.pop("ANTHROPIC_API_KEY", None)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    p = subprocess.Popen([str(c) for c in cmd], cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding="utf-8", errors="replace", creationflags=flags)
    for line in p.stdout:
        if log:
            log(line.rstrip())
    return p.wait()


# ---------- helpers ----------

def _gb(n) -> float:
    return round(float(n) / 2**30, 2)


def _item(iid, label, kind, gb, status="wait", **args) -> dict:
    return {"id": iid, "label": label, "kind": kind, "gb": gb, "status": status, "done_gb": 0.0, "speed": 0.0,
            "error": None, "args": args}


def _venv_py(venv: Path) -> Path:
    return Path(venv) / "Scripts" / "python.exe"


def _req_hash(req: Path) -> str:
    try:
        return hashlib.sha256(Path(req).read_bytes()).hexdigest()
    except OSError:
        return ""


def _venv_ready(venv: Path, req: Path | None = None) -> bool:
    """venv có python và đã cài xong requirements (dấu .ugc_installed = sha256 của file requirements).
    Có `req` thì dấu phải khớp, requirements đổi sau khi cập nhật app thì cài lại."""
    mark = Path(venv) / ".ugc_installed"
    if not (_venv_py(venv).exists() and mark.exists()):
        return False
    if req is None:
        return True
    try:
        return mark.read_text(encoding="utf-8").strip() == _req_hash(req)
    except OSError:
        return False


PIPELINE_STAMP = ".ugc_pipeline_version"


def pipeline_hash(src: Path) -> str:
    h = hashlib.sha256()
    src = Path(src)
    for f in sorted(src.rglob("*")):
        if f.is_dir() or "__pycache__" in f.parts or f.suffix == ".pyc":
            continue
        h.update(f.relative_to(src).as_posix().encode("utf-8") + b"\0" + f.read_bytes() + b"\0")
    return h.hexdigest()


def _pipeline_current(runtime: Path) -> bool:
    d = Path(runtime) / "pipeline"
    try:
        return (d / "run_video.py").is_file() and (d / PIPELINE_STAMP).read_text(encoding="utf-8").strip() == pipeline_hash(setup_detect.pipeline_dir())
    except OSError:
        return False


def _extract_zip(zpath: Path, dest: Path, *, strip_top=False, only=None, keep_existing=True) -> None:
    """Giải nén an toàn (chống zip-slip). Mặc định không ghi đè file có sẵn."""
    dest = Path(dest)
    root = dest.resolve()
    with zipfile.ZipFile(zpath) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename
            if only is not None:
                base = name.rsplit("/", 1)[-1]
                if base not in only:
                    continue
                rel = base
            else:
                rel = name.split("/", 1)[1] if strip_top and "/" in name else name
            if not rel:
                continue
            target = (dest / rel).resolve()
            if target != root and root not in target.parents:
                raise SetupError("zip", "File nén có đường dẫn không hợp lệ.")
            if keep_existing and target.exists():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + ".tmp")      # ghi ra .tmp rồi đổi tên: bị ngắt giữa chừng không để lại file cụt
            with zf.open(info) as src, open(part, "wb") as out:
                shutil.copyfileobj(src, out)
            os.replace(part, target)


_cfg_lock = threading.Lock()


def _save_cfg(**kv) -> None:
    # Model chạy song song với dòng cài: load -> merge -> save phải tuần tự, vì install_cfg.save dùng chung
    # một file .tmp (hai luồng cùng save thì luồng sau os.replace báo FileNotFoundError) và merge sẽ mất khóa.
    with _cfg_lock:
        d = install_cfg.load()
        d.update({k: str(v) for k, v in kv.items()})
        install_cfg.save(d)


def _comfy_lock() -> dict:
    return json.loads((setup_detect.pipeline_dir() / "comfy.lock").read_text(encoding="utf-8"))


def _comfy_zip_url(lock: dict) -> str:
    repo = urlparse(lock["repo"]).path.strip("/")
    return f"https://codeload.github.com/{repo}/zip/{lock['commit']}"


def _yaml_has_entry(yaml: Path) -> bool:
    try:
        return re.search(r"(?m)^ugc_studio:\s*$", Path(yaml).read_text(encoding="utf-8", errors="replace")) is not None
    except OSError:
        return False


def add_yaml_entry(yaml: Path, models_dir: Path) -> None:
    """Thêm khối `ugc_studio:` vào extra_model_paths.yaml. Sao lưu .bak trước, chỉ nối thêm, không đổi dòng cũ."""
    yaml, models_dir = Path(yaml), Path(models_dir)
    old = b""
    if yaml.exists():
        old = yaml.read_bytes()
        if _yaml_has_entry(yaml):
            return
        bak = yaml.with_name(yaml.name + ".bak")
        if bak.exists():
            bak = yaml.with_name(f"{yaml.name}.bak-{datetime.now():%Y%m%d-%H%M%S}")
        shutil.copy2(yaml, bak)
    nl = "\r\n" if b"\r\n" in old else "\n"
    lines = ["ugc_studio:", f"    base_path: '{models_dir}'"] + [f"    {f}: {f}/" for f in YAML_FOLDERS]
    block = nl.join(lines) + nl
    prefix = b"" if not old else (b"" if old.endswith(b"\n") else nl.encode()) + nl.encode()
    yaml.parent.mkdir(parents=True, exist_ok=True)
    with open(yaml, "ab") as fh:
        fh.write(prefix + block.encode("utf-8"))


# ---------- kế hoạch ----------

def plan(choice: dict, detect: dict, extras: set[str]) -> list[dict]:
    """Danh sách dòng cài, thứ tự cố định: uv, ffmpeg, pipeline, venv (pipeline, voice, ocr), comfy, yaml, model (lớn trước).

    choice: {"models","runtime",...} đường dẫn; tùy chọn "comfy": "reuse"|"own", "yaml_consent": bool.
    detect: {"comfy": {"dir","compat"}|None, "ffmpeg": đường dẫn có sẵn|None, "reuse": {id,...}}.
    Không ghi gì vào ComfyUI của người dùng trừ yaml khi họ đồng ý (yaml_consent)."""
    runtime = Path(choice["runtime"])
    models_dir = Path(choice["models"])
    force_reuse = set(detect.get("reuse") or ())
    items: list[dict] = []

    def add(iid, label, kind, gb, exists, **args):
        items.append(_item(iid, label, kind, gb, "reuse" if exists or iid in force_reuse else "wait", **args))

    ff = detect.get("ffmpeg")
    add("ffmpeg", "ffmpeg", "ffmpeg", 0.2, bool(ff) or any((runtime / "ffmpeg").glob("**/bin/ffmpeg.exe")),
        runtime=str(runtime))
    if paths.STANDALONE:        # chạy từ mã nguồn / exe trong repo thì dùng thẳng pipeline/ của repo, không chép
        add("pipeline", "Script dựng video", "pipeline", 0.01, _pipeline_current(runtime), runtime=str(runtime))
    pdir = setup_detect.pipeline_dir()
    for name, label in (("pipeline", "Môi trường Python (dựng video)"), ("voice", "Môi trường giọng đọc"),
                        ("ocr", "Môi trường nhận diện chữ")):
        venv = runtime / "venvs" / name
        add(f"venv-{name}", label, "venv", VENV_GB[name], _venv_ready(venv, pdir / f"requirements-{name}.txt"),
            runtime=str(runtime), name=name)

    comfy = detect.get("comfy")
    compat = (comfy or {}).get("compat") or {}
    mode = choice.get("comfy")
    own_dir = runtime / "ComfyUI"
    comfy_dir = None
    if comfy and compat.get("ok"):
        if mode != "own":
            comfy_dir = Path(comfy["dir"])
            add("comfy", "ComfyUI (dùng lại bản có sẵn)", "comfy", 0, True)
    elif comfy and compat.get("owned"):
        comfy_dir = Path(comfy["dir"])
        add("comfy", "ComfyUI", "comfy", 0, True)
    if comfy_dir is None and (mode == "own" or not comfy):
        comfy_dir = own_dir
        add("comfy", "ComfyUI", "comfy", 4.0, (own_dir / "main.py").exists() and _venv_ready(own_dir / ".venv", pdir / "requirements-comfy.txt"),
            runtime=str(runtime), dir=str(own_dir))
    if comfy_dir is not None:
        mine = comfy_dir == own_dir or bool(compat.get("owned"))
        if mine or choice.get("yaml_consent"):
            y = comfy_dir / "extra_model_paths.yaml"
            add("yaml", "Đường dẫn model cho ComfyUI", "yaml", 0, _yaml_has_entry(y), yaml=str(y), models=str(models_dir))

    # Model HF có trong BẤT KỲ cache nào (mặc định, HF_HOME/HF_HUB_CACHE, OmniVoice, <models>\hf) là dùng lại.
    # Không đụng os.environ: chỗ tải mới được truyền tường minh (hf_extra).
    entries = models.scan(models_dir, hf_extra=models_dir / "hf")["models"]
    cat = {m["id"]: m for m in models.load_catalog()["models"]}
    rows = []
    for e in entries:
        m = cat.get(e["id"], {})
        if e["id"] not in setup_detect.REQUIRED_MODELS and e["id"] not in setup_detect.OPTIONAL_MODELS:
            continue
        if not m.get("manage") or m.get("commercial") is False or m.get("kind") not in ("comfy", "hf"):
            continue
        installed = e["state"] == "installed"
        optional = e["id"] in setup_detect.OPTIONAL_MODELS
        if optional and e["id"] not in extras and not installed:
            continue
        if not installed and not e.get("downloadable"):
            continue
        rows.append((e.get("total_bytes") or 0, e, installed))
    for total, e, installed in sorted(rows, key=lambda r: -r[0]):
        add(f"model-{e['id']}", e["name"], "model", _gb(total), installed, mid=e["id"], models=str(models_dir))
    if any(i["kind"] in ("venv", "comfy") and i["status"] == "wait" for i in items):   # uv chỉ cần khi có venv/ComfyUI phải cài
        uv_ok = (runtime / "bin" / "uv.exe").exists()
        items.insert(0, _item("uv", "Trình cài thư viện (uv)", "uv", 0.1, "reuse" if uv_ok else "wait", runtime=str(runtime)))
    return _only(items)


def _only(items: list[dict]) -> list[dict]:
    """Biến test UGC_SETUP_ONLY=uv,ffmpeg,venv-pipeline,whisper_small: chỉ giữ các dòng được nêu (mã dòng, hoặc mã model
    không có tiền tố "model-"). Chỉ có tác dụng khi chạy từ mã nguồn (dev); bản exe đã đóng gói bỏ qua."""
    raw = os.environ.get("UGC_SETUP_ONLY", "")
    if getattr(sys, "frozen", False) or not raw.strip():
        return items
    keep = {x.strip() for x in raw.split(",") if x.strip()}
    return [i for i in items if i["id"] in keep or i["id"].removeprefix("model-") in keep]


# ---------- hàng đợi ----------

class SetupRunner:
    def __init__(self, state_file: Path, *, opener=urllib.request.urlopen, run=_default_run, log_dir: Path):
        self.state_file = Path(state_file)
        self._opener = _guard(opener)
        self._run = run
        self.log_dir = Path(log_dir)
        self._lock = threading.RLock()
        self._cv = threading.Condition(self._lock)
        self._items: list[dict] = []
        self._running: dict[str, threading.Event] = {}
        self._paused = False
        self._log_fh = None

    # --- API ---
    def start(self, items: list[dict]) -> None:
        with self._lock:
            if self._running:
                raise SetupError("busy", "Hàng đợi cài đang chạy.")
            saved = self._load_saved()
            self._items = [dict(i, args=dict(i.get("args") or {})) for i in items]
            for it in self._items:
                s = saved.get(it["id"])     # chỉ khôi phục "done" khi cùng id VÀ cùng tham số (đường dẫn)
                if s and s[0] == "done" and s[1] == it["args"] and it["status"] == "wait":
                    it["status"], it["done_gb"] = "done", it["gb"]
            self.log_dir.mkdir(parents=True, exist_ok=True)
            if self._log_fh is None:
                self._log_fh = open(self.log_dir / f"install-{datetime.now():%Y%m%d-%H%M%S}.log", "a", encoding="utf-8")
            self._paused = False
            self._save_state()
            self._pump()

    def pause(self) -> None:
        with self._lock:
            self._paused = True
            for ev in self._running.values():
                ev.set()
            self._log("Tạm dừng.")

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            self._log("Tiếp tục.")
            self._pump()

    def retry(self, item_id: str) -> None:
        with self._lock:
            for it in self._items:
                if it["id"] == item_id and it["status"] == "error":
                    it["status"], it["error"] = "wait", None
            self._save_state()
            self._pump()

    def busy(self) -> bool:
        with self._lock:
            return bool(self._running)

    def join(self, timeout=None) -> bool:
        with self._cv:
            return self._cv.wait_for(lambda: not self._running, timeout)

    def snapshot(self) -> dict:
        with self._lock:
            items = [dict(i) for i in self._items]
            todo = [i for i in items if i["status"] != "reuse"]
            total = sum(i["gb"] for i in todo)
            done = sum(i["gb"] if i["status"] == "done" else min(i["done_gb"], i["gb"]) for i in todo)
            speed = sum(i["speed"] for i in items if i["status"] == "run")
            eta = int((total - done) * 2**30 / speed) if speed > 0 else None
            return {"items": items, "total_gb": round(total, 2), "done_gb": round(done, 2), "eta_s": eta,
                    "paused": self._paused, "finished": self._finished()}

    # --- nội bộ ---
    def _finished(self) -> bool:
        return (not self._running and not self._paused
                and not any(i["status"] == "wait" and self._eligible(i) for i in self._items))

    def _eligible(self, it) -> bool:
        if it["kind"] == "model":
            return True
        for o in self._items:
            if o is it:
                break
            if o["kind"] != "model" and o["status"] not in ("done", "reuse"):
                return False
        return True

    def _pump(self) -> None:
        if self._paused:
            return
        for it in self._items:
            if len(self._running) >= MAX_PARALLEL:
                break
            if it["status"] == "wait" and self._eligible(it):
                it["status"], it["error"] = "run", None
                ev = threading.Event()
                self._running[it["id"]] = ev
                self._save_state()
                threading.Thread(target=self._worker, args=(it, ev), daemon=True).start()
        self._cv.notify_all()

    def _worker(self, it, cancel) -> None:
        self._log(f"Bắt đầu: {it['label']}")
        err, status = None, "done"
        try:
            self._exec(it, cancel)
        except models.Cancelled:
            status = "wait"
        except JobError as e:
            status, err = "error", e.message
        except Exception as e:                     # lỗi lạ: báo dòng này, không làm sập hàng đợi
            status, err = "error", f"{type(e).__name__}: {e}"
        with self._lock:
            it["status"] = status
            it["error"] = _scrub(err) if err else None
            it["speed"] = 0.0
            if status == "done":
                it["done_gb"] = it["gb"]
            self._log(f"{it['label']}: {status}" + (f" ({it['error']})" if err else ""))
            self._running.pop(it["id"], None)
            self._save_state()
            self._pump()
            self._cv.notify_all()

    def _load_saved(self) -> dict:
        try:
            d = json.loads(self.state_file.read_text(encoding="utf-8"))
            return {i["id"]: (i["status"], i.get("args")) for i in d.get("items", [])}
        except (OSError, ValueError, KeyError, TypeError):
            return {}

    def _save_state(self) -> None:
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_file.with_name(self.state_file.name + ".tmp")
        tmp.write_text(json.dumps({"items": self._items}, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.state_file)

    def _log(self, line: str) -> None:
        if self._log_fh is None:
            return
        with self._lock:
            self._log_fh.write(f"{datetime.now():%H:%M:%S} {_scrub(line)}\n")
            self._log_fh.flush()

    def _progress(self, it):
        t0 = time.monotonic()

        def tick(done_b, total_b=0, bps=None):
            dt = time.monotonic() - t0
            it["done_gb"] = max(done_b, 0) / 2**30
            it["speed"] = bps if bps is not None else (done_b / dt if dt > 0.5 else 0.0)
        return tick

    def _download(self, url: str, dest: Path, cancel, it) -> None:
        """Tải chung: .part + Range + kiểm host (kể cả sau chuyển hướng). Zip đã tải đủ thì dùng lại."""
        dest = Path(dest)
        if dest.exists() and zipfile.is_zipfile(dest):
            return
        st = {"n": 0}
        tick = self._progress(it)

        def on(n):
            st["n"] += n
            tick(st["n"])
        models._fetch({"dest": dest, "bytes": 0, "url": url}, dest.parent, cancel, on, self._opener)

    def _sh(self, cmd, cwd=None) -> None:
        self._log("$ " + " ".join(str(c) for c in cmd))
        code = self._run([str(c) for c in cmd], cwd=cwd, env=None, log=self._log)
        if code != 0:
            raise SetupError("run", f"Lệnh cài lỗi (mã {code}). Xem nhật ký cài.")

    def _uv(self, runtime: Path) -> Path:
        uv = runtime / "bin" / "uv.exe"
        return uv

    def _make_venv(self, uv: Path, venv: Path, req: Path) -> None:
        if not _venv_py(venv).exists():
            self._sh([uv, "venv", "--python", PY_VERSION, venv])
        self._sh([uv, "pip", "install", "--python", _venv_py(venv), "--index-strategy", "unsafe-best-match",
                  "-r", req])
        (Path(venv) / ".ugc_installed").write_text(_req_hash(req), encoding="utf-8")

    def _exec(self, it, cancel) -> None:
        a, kind = it["args"], it["kind"]
        if kind == "uv":
            runtime = Path(a["runtime"])
            z = runtime / "downloads" / f"uv-{UV_VERSION}.zip"
            self._download(UV_URL, z, cancel, it)
            _extract_zip(z, runtime / "bin", only={"uv.exe", "uvx.exe", "uvw.exe"})
            z.unlink()
            _save_cfg(runtime_dir=runtime)
        elif kind == "ffmpeg":
            runtime = Path(a["runtime"])
            z = runtime / "downloads" / "ffmpeg-release-essentials.zip"
            self._download(FFMPEG_URL, z, cancel, it)
            _extract_zip(z, runtime / "ffmpeg")
            z.unlink()
            found = sorted((runtime / "ffmpeg").glob("**/bin/ffmpeg.exe"))
            if not found:
                raise SetupError("zip", "Không thấy ffmpeg.exe trong file đã tải.")
            _save_cfg(ffmpeg=found[0].parent)
        elif kind == "pipeline":
            dest = Path(a["runtime"]) / "pipeline"
            src = setup_detect.pipeline_dir()
            for f in sorted(src.rglob("*")):
                if f.is_dir() or "__pycache__" in f.parts or f.suffix == ".pyc":
                    continue
                t = dest / f.relative_to(src)      # chỉ ghi đè file của app nằm trong <runtime>\pipeline
                t.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, t)
            (dest / PIPELINE_STAMP).write_text(pipeline_hash(src), encoding="utf-8")
        elif kind == "venv":
            runtime, name = Path(a["runtime"]), a["name"]
            venv = runtime / "venvs" / name
            self._make_venv(self._uv(runtime), venv, setup_detect.pipeline_dir() / f"requirements-{name}.txt")
            _save_cfg(**{k: _venv_py(venv) for k in VENV_KEYS[name]})
        elif kind == "comfy":
            self._install_comfy(Path(a["dir"]), Path(a["runtime"]), cancel, it)
        elif kind == "yaml":
            add_yaml_entry(Path(a["yaml"]), Path(a["models"]))
        elif kind == "model":
            mdir = Path(a["models"])
            cm = next((m for m in models.load_catalog()["models"] if m["id"] == a["mid"]), {})
            app_hf = cm.get("kind") == "hf" and not cm.get("hf_cache")     # tải vào <models>\hf (không phải cache OmniVoice)
            tick = self._progress(it)
            models.download(a["mid"], mdir, cancel, lambda d, t, bps: tick(d, t, bps), opener=self._opener,
                            hf_extra=(mdir / "hf") if app_hf else None)
            _save_cfg(models_dir=mdir, **({"hf_app_cache": "1"} if app_hf else {}))
        else:
            raise SetupError("kind", f"Loại dòng không biết: {kind}")

    def _install_comfy(self, d: Path, runtime: Path, cancel, it) -> None:
        if d.exists() and any(d.iterdir()) and not (d / "main.py").exists():
            raise SetupError("exists", "Thư mục ComfyUI đích đã có file khác, không ghi đè.")
        lock = _comfy_lock()
        z = runtime / "downloads" / f"ComfyUI-{lock['commit'][:8]}.zip"
        self._download(_comfy_zip_url(lock), z, cancel, it)
        _extract_zip(z, d, strip_top=True)
        z.unlink()
        self._make_venv(self._uv(runtime), d / ".venv", setup_detect.pipeline_dir() / "requirements-comfy.txt")
        _save_cfg(comfy_dir=d, comfy_owned="1")


# ---------- cập nhật ComfyUI do app cài ----------

def comfy_update(comfy_dir, *, opener=urllib.request.urlopen, run=_default_run, uv: Path | None = None,
                 log=None) -> None:
    """Chỉ cho ComfyUI do app cài (owned): đổi tên .venv -> .venv.bak-<bản cũ>, tải zip theo comfy.lock, cài lại venv."""
    d = Path(comfy_dir)
    if not setup_detect.comfy_compat(d, object_info=None)["owned"]:
        raise SetupError("owned", "ComfyUI này không do app cài, app không tự cập nhật.")
    lock = _comfy_lock()
    old = setup_detect.comfy_version(d) or "unknown"
    uv = Path(uv) if uv else Path(install_cfg.get("runtime_dir") or d.parent) / "bin" / "uv.exe"
    guarded = _guard(opener)
    dl = d.parent / "downloads"
    z = dl / f"ComfyUI-{lock['commit'][:8]}.zip"
    models._fetch({"dest": z, "bytes": 0, "url": _comfy_zip_url(lock)}, dl, threading.Event(), lambda n: None, guarded)
    venv = d / ".venv"
    if venv.exists():
        bak = d / f".venv.bak-{old}"
        n = 1
        while bak.exists():
            bak = d / f".venv.bak-{old}-{n}"
            n += 1
        venv.rename(bak)
    keep = ("custom_nodes", "models", "user", "input", "output")
    _extract_zip_update(z, d, keep)
    z.unlink()
    out = log or (lambda s: None)
    for cmd in ([uv, "venv", "--python", PY_VERSION, venv],
                [uv, "pip", "install", "--python", _venv_py(venv), "--index-strategy", "unsafe-best-match", "-r",
                 setup_detect.pipeline_dir() / "requirements-comfy.txt"]):
        if run([str(c) for c in cmd], cwd=None, env=None, log=out) != 0:
            raise SetupError("run", "Cài lại môi trường ComfyUI lỗi. Bản cũ giữ ở " + str(d / f".venv.bak-{old}"))
    (venv / ".ugc_installed").write_text(_req_hash(setup_detect.pipeline_dir() / "requirements-comfy.txt"), encoding="utf-8")


def _extract_zip_update(z: Path, d: Path, keep: tuple) -> None:
    """Giải nén đè lên ComfyUI do app cài, nhưng không đụng thư mục dữ liệu của người dùng."""
    tmp = d.parent / f".update-{os.getpid()}"
    try:
        _extract_zip(z, tmp, strip_top=True, keep_existing=False)
        for f in tmp.rglob("*"):
            rel = f.relative_to(tmp)
            if f.is_dir() or rel.parts[0] in keep:
                continue
            t = d / rel
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, t)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
