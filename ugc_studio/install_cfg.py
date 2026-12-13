"""Đường dẫn máy của người dùng: env -> install.json -> mặc định cũ (trước đợt 7).

install.json ở %LOCALAPPDATA%\\UGCStudio\\install.json (UGC_INSTALL_JSON đổi chỗ, dùng cho test).
Chỉ chứa đường dẫn, không chứa API key.
"""
import json
import os
import shutil
import sys
import threading
from pathlib import Path

KEYS = ("comfy_dir", "comfy_owned", "models_dir", "runtime_dir", "pipeline_py", "vox_py", "whisper_py",
        "ocr_py", "ffmpeg", "claude", "data_root", "tmp_dir", "hf_app_cache")

ENV_OF = {
    "comfy_dir": "COMFY_DIR",
    "comfy_owned": "UGC_COMFY_OWNED",
    "models_dir": "UGC_MODELS_DIR",
    "runtime_dir": "UGC_RUNTIME_DIR",
    "pipeline_py": "UGC_PYTHON",
    "vox_py": "UGC_VOX_PY",
    "whisper_py": "UGC_WHISPER_PY",
    "ocr_py": "UGC_OCR_PY",
    "ffmpeg": "UGC_FFMPEG",
    "claude": "UGC_CLAUDE",
    "data_root": "UGC_DATA_ROOT",
    "tmp_dir": "UGC_TMP",
    "hf_app_cache": "UGC_HF_APP_CACHE",     # "1" = app đã tải model HF vào <models_dir>\\hf
}


_save_lock = threading.Lock()


def path() -> Path:
    if os.environ.get("UGC_INSTALL_JSON"):
        return Path(os.environ["UGC_INSTALL_JSON"])
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    return Path(base) / "UGCStudio" / "install.json"


def load() -> dict:
    try:
        d = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    return {k: v for k, v in d.items() if k in KEYS and isinstance(v, str) and v}


def save(data: dict) -> None:
    bad = [k for k in data if k not in KEYS]
    if bad:
        raise ValueError(f"Khóa không hợp lệ trong install.json: {', '.join(sorted(bad))}")
    for k, v in data.items():
        if not isinstance(v, str):
            raise ValueError(f"Giá trị của {k} phải là chuỗi")
    with _save_lock:   # Windows: os.replace/copy2 đồng thời lên cùng file báo Access is denied
        p = path()
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{p.name}.{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        if p.exists():
            shutil.copy2(p, p.with_name(p.name + ".bak"))
        os.replace(tmp, p)


def get(key: str) -> str | None:
    """env -> install.json -> None."""
    v = os.environ.get(ENV_OF[key])
    if v:
        return v
    return load().get(key) or None


def local_root() -> Path:
    """%LOCALAPPDATA%\\UGCStudio: chỗ app ghi settings, logs, dữ liệu khi exe nằm ngoài repo."""
    return Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")) / "UGCStudio"


def is_app_root(d: Path) -> bool:
    return (d / "ugc_studio" / "app.py").is_file() and (d / "pipeline" / "run_video.py").is_file()


def find_app_root(exe: Path) -> Path | None:
    """Thư mục repo ugc-studio/ chứa exe (đi ngược lên từ exe), None nếu exe nằm ngoài repo."""
    for d in Path(exe).resolve().parents:
        if is_app_root(d):
            return d
    return None


def default_data_root() -> Path:
    """Gốc dữ liệu khi không cấu hình. Chạy từ mã nguồn: real-character/ (như trước đợt 7).
    Exe trong repo: cũng real-character/. Exe ngoài repo: %LOCALAPPDATA%\\UGCStudio\\data (không trỏ vào _MEIPASS)."""
    if not getattr(sys, "frozen", False):
        return Path(__file__).resolve().parents[2]
    app = find_app_root(Path(sys.executable))
    return app.parent if app else local_root() / "data"


def _default_vox() -> str:
    return os.path.expandvars(r"%APPDATA%\OmniVoice\engines\voxcpm2\voxcpm2\.venv\Scripts\python.exe")


def resolved() -> dict[str, str]:
    """Mọi khóa sau khi áp mặc định cũ. Khóa không có mặc định cũ thì là chuỗi rỗng."""
    root = default_data_root()                            # real-character/ (mã nguồn / exe trong repo)
    out = {k: get(k) or "" for k in KEYS}
    out["data_root"] = out["data_root"] or str(root)
    out["comfy_dir"] = out["comfy_dir"] or r"D:\AI\ComfyUI"
    out["models_dir"] = out["models_dir"] or r"C:\AI\models"
    out["pipeline_py"] = out["pipeline_py"] or "python"
    out["vox_py"] = out["vox_py"] or _default_vox()
    out["whisper_py"] = out["whisper_py"] or out["vox_py"]
    out["ocr_py"] = out["ocr_py"] or r"D:\AI\ocr-venv\Scripts\python.exe"
    out["tmp_dir"] = out["tmp_dir"] or str(Path(out["data_root"]).anchor + "ugc-tmp")
    return out
