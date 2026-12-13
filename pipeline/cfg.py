"""Đường dẫn máy cho các script pipeline. Chỉ dùng stdlib, chỉ đọc biến môi trường.

App (ugc_studio.render.pipeline_env) đặt các biến này; thiếu biến thì dùng mặc định cũ trước đợt 7.
Script chạy trong venv ngoài với -I nên không import được ugc_studio: mọi thứ đi qua file này.
Đây là nơi duy nhất trong pipeline/ được giữ đường dẫn mặc định cũ.
"""
import glob
import os
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_COMFY_DIR = r"D:\AI\ComfyUI"
DEFAULT_MODELS_DIR = r"C:\AI\models"
DEFAULT_OCR_PY = r"D:\AI\ocr-venv\Scripts\python.exe"
DEFAULT_COMFY_URL = "http://127.0.0.1:8188"


def _env(name: str) -> str | None:
    v = os.environ.get(name)
    return v if v else None


def data_root() -> str:
    """Gốc dữ liệu (real-character/): chứa chars/, products/, videos/, voices/."""
    return _env("UGC_DATA_ROOT") or str(Path(__file__).resolve().parents[2])


def comfy_dir() -> str:
    return _env("COMFY_DIR") or DEFAULT_COMFY_DIR


def comfy_sage() -> bool:
    """ComfyUI này có sageattention không. Cờ --use-sage-attention làm ComfyUI thoát nếu thiếu thư viện,
    nên chỉ bật khi tìm thấy (hoặc UGC_COMFY_SAGE=1|0 ép). Dò .venv của app và bản portable (python_embeded)."""
    v = _env("UGC_COMFY_SAGE")
    if v is not None:
        return v.strip().lower() in ("1", "true", "yes", "on")
    d = Path(comfy_dir())
    for base in (d / ".venv" / "Lib" / "site-packages", d / "python_embeded" / "Lib" / "site-packages",
                 d.parent / "python_embeded" / "Lib" / "site-packages"):
        if (base / "sageattention").is_dir():
            return True
    return False


def comfy_out() -> str:
    return os.path.join(comfy_dir(), "output")


def comfy_url() -> str:
    return _env("UGC_COMFY_URL") or DEFAULT_COMFY_URL


def comfy_port() -> int:
    return urlparse(comfy_url()).port or 8188


def models_dir() -> str:
    return _env("UGC_MODELS_DIR") or DEFAULT_MODELS_DIR


def face_models() -> str:
    return os.path.join(models_dir(), "face")


def ocr_py() -> str:
    return _env("UGC_OCR_PY") or DEFAULT_OCR_PY


def vox_py() -> str:
    return _env("UGC_VOX_PY") or os.path.expandvars(
        r"%APPDATA%\OmniVoice\engines\voxcpm2\voxcpm2\.venv\Scripts\python.exe")


def whisper_py() -> str:
    return _env("UGC_WHISPER_PY") or vox_py()


def voxcpm_snapshot() -> str:
    """Thư mục snapshot VoxCPM2: tìm trong HF_HUB_CACHE trước (nếu có), rồi tới cache cũ."""
    pats = []
    if _env("HF_HUB_CACHE"):
        pats.append(os.path.join(os.environ["HF_HUB_CACHE"], "models--openbmb--VoxCPM2", "snapshots", "*"))
    pats.append(os.path.expandvars(r"%LOCALAPPDATA%\OmniVoice\hf_cache\models--openbmb--VoxCPM2\snapshots\*"))
    for p in pats:
        hits = glob.glob(p)
        if hits:
            return hits[0]
    raise FileNotFoundError("Không thấy model VoxCPM2 (snapshot) trong HF_HUB_CACHE hay cache mặc định")
