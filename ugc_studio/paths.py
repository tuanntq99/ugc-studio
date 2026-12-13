"""Đường dẫn dùng chung. DATA_ROOT đổi được bằng UGC_DATA_ROOT (chỉ cho test store/api).

Bản exe (PyInstaller): giao diện `ui/` nằm trong gói (RES_ROOT = sys._MEIPASS); APP_ROOT là thư mục repo
`ugc-studio/` tìm bằng cách đi ngược lên từ chỗ đặt exe (exe nằm trong `ugc-studio/dist/...`), để
settings.json, logs và DATA_ROOT dùng chung với khi chạy `python -m ugc_studio.app`.
Exe nằm ngoài repo (bản phát hành): APP_ROOT = %LOCALAPPDATA%\\UGCStudio, SCRIPTS = <runtime_dir>\\pipeline.
"""
import os
import sys
from pathlib import Path

from . import install_cfg

FROZEN = bool(getattr(sys, "frozen", False))
_SRC_ROOT = Path(__file__).resolve().parents[1]


_is_app_root = install_cfg.is_app_root
find_app_root = install_cfg.find_app_root   # một nguồn duy nhất (install_cfg) để tránh vòng import


def _standalone() -> bool:
    """Exe chạy ngoài repo: settings/logs/dữ liệu ở %LOCALAPPDATA%\\UGCStudio, pipeline ở thư mục runtime đã cài."""
    return FROZEN and not os.environ.get("UGC_APP_ROOT") and find_app_root(Path(sys.executable)) is None


def _app_root() -> Path:
    if os.environ.get("UGC_APP_ROOT"):
        return Path(os.environ["UGC_APP_ROOT"])
    if not FROZEN:
        return _SRC_ROOT
    return find_app_root(Path(sys.executable)) or install_cfg.local_root()


def _scripts() -> Path:
    if not STANDALONE:
        return APP_ROOT / "pipeline"
    rt = install_cfg.get("runtime_dir")
    if rt and (Path(rt) / "pipeline" / "run_video.py").is_file():
        return Path(rt) / "pipeline"
    return RES_ROOT / "pipeline"   # chưa cài runtime: dùng bản trong gói để doctor/setup không lỗi


RES_ROOT = Path(getattr(sys, "_MEIPASS", _SRC_ROOT))                   # chứa ui/
APP_ROOT = _app_root()                                                  # ugc-studio/
STANDALONE = _standalone()
APP_ROOT_FOUND = STANDALONE or _is_app_root(APP_ROOT)
# real-character/: UGC_DATA_ROOT -> install.json -> mặc định (exe ngoài repo: %LOCALAPPDATA%\\UGCStudio\\data)
DATA_ROOT = Path(install_cfg.get("data_root") or (install_cfg.default_data_root() if STANDALONE else APP_ROOT.parent))
SCRIPTS = _scripts()                    # repo: ugc-studio/pipeline; exe ngoài repo: <runtime_dir>\\pipeline (chưa cài: bản trong gói)
# Thư mục làm việc của claude -p: CLI tự gửi đường dẫn này cho Anthropic, nên đặt ở gốc ổ, không có tên người (spec §8.5)
APP_TMP = Path(install_cfg.get("tmp_dir") or Path(APP_ROOT.anchor) / "ugc-tmp")   # UGC_TMP -> install.json -> mặc định cũ
LOGS = APP_ROOT / "logs"
COMFY_DIR = Path(install_cfg.get("comfy_dir") or install_cfg.resolved()["comfy_dir"])
COMFY_PY = COMFY_DIR / ".venv" / "Scripts" / "python.exe"
