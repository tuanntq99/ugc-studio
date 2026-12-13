"""Kiểm tra máy nhỏ: claude, scripts, ComfyUI, OWLv2, ổ đĩa. Màn hình sức khỏe trong UI đọc kết quả này."""
import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from . import paths
from .claude_bridge import clean_env, find_claude

TIMEOUT = 5
MIN_FREE_GB = 10
OWL_DIR = "models--google--owlv2-base-patch16-ensemble"
SCRIPT_FILES = ("validate_shots.py", "gen_keyframes.py", "run_video.py")


@dataclass
class Check:
    id: str
    ok: bool
    level: str   # "ok" | "warn" | "bad"
    label: str
    fix: str | None = None


def _mk(id_: str, level: str, label: str, fix: str | None = None) -> Check:
    return Check(id_, level == "ok", level, label, fix)


def _run(runner, cmd):
    return runner(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                  timeout=TIMEOUT, env=clean_env(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _api_key_check(api_key, verify) -> Check:
    """Chế độ API key: kiểm key thật qua verify (auth status không kiểm key, spike part6)."""
    fix = "Vào Cài đặt → Claude để nhập API key."
    if not api_key:
        return _mk("claude_auth", "bad", "Chưa nhập API key", fix)
    v = verify(api_key)
    if v in ("ok", "rate_limit"):
        return _mk("claude_auth", "ok", f"Dùng API key …{api_key[-4:]}")
    if v == "invalid":
        return _mk("claude_auth", "bad", "API key không hợp lệ", fix)
    return _mk("claude_auth", "warn", "Không kiểm được API key (lỗi mạng)", "Kiểm tra kết nối mạng rồi bấm Kiểm tra lại.")


def _claude_checks(runner, mode="cli", api_key=None, verify=None) -> list[Check]:
    install = "Cài Claude Code (npm i -g @anthropic-ai/claude-code) rồi mở lại app."
    try:
        cmd = find_claude()
    except FileNotFoundError:
        return [_mk("claude_cli", "bad", "Không tìm thấy lệnh claude", install),
                _mk("claude_auth", "bad", "Chưa kiểm tra được đăng nhập Claude", install)]
    out = []
    try:
        p = _run(runner, cmd + ["--version"])
        if p.returncode == 0:
            out.append(_mk("claude_cli", "ok", f"Claude CLI {(p.stdout or '').strip()}"))
        else:
            out.append(_mk("claude_cli", "bad", "Claude CLI chạy lỗi", install))
    except (subprocess.TimeoutExpired, OSError):
        out.append(_mk("claude_cli", "bad", "Claude CLI không phản hồi", "Thử chạy `claude --version` trong terminal; cài lại nếu vẫn lỗi."))
    if mode == "api_key":
        from .keystore import verify as _default_verify
        out.append(_api_key_check(api_key, verify or _default_verify))
        return out
    login = "Chạy `claude auth login` trong terminal để đăng nhập."
    try:
        p = _run(runner, cmd + ["auth", "status"])
        logged = False
        if p.returncode == 0:
            try:
                data = json.loads(p.stdout)
                logged = isinstance(data, dict) and data.get("loggedIn") is True
            except ValueError:
                pass
        out.append(_mk("claude_auth", "ok", "Đã đăng nhập Claude") if logged
                   else _mk("claude_auth", "bad", "Chưa đăng nhập Claude", login))
    except (subprocess.TimeoutExpired, OSError):
        out.append(_mk("claude_auth", "bad", "Không kiểm tra được đăng nhập Claude (quá thời gian)", login))
    return out


def _imports(runner, py: str, module: str) -> bool:
    try:
        return _run(runner, [py, "-c", f"import {module}"]).returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def _pipeline_checks(runner) -> list[Check]:
    """Nhóm kiểm cho render ⑤, dùng lại đường dẫn/tên của render.py. Thiếu chỉ cảnh báo, không chặn ①–④."""
    from . import render   # nhập muộn: render.py nhập doctor
    py = render.pipeline_python()
    has_pil, has_cv2 = _imports(runner, py, "PIL"), _imports(runner, py, "cv2")
    miss = [t for t in ("ffmpeg", "ffprobe", "curl") if render._which(t) is None]
    vox, whisper = render.voice_paths()
    no_voice = [n for n, p in (("OmniVoice", vox), ("Whisper", whisper)) if not Path(p).is_file()]
    comfy_ok = Path(paths.COMFY_DIR).is_dir() and Path(paths.COMFY_PY).is_file()
    return [
        _mk("pipeline_python", "ok" if has_pil else "warn",
            "Python của pipeline có Pillow" if has_pil else "Python của pipeline thiếu Pillow",
            "Đặt biến UGC_PYTHON trỏ python có Pillow."),
        _mk("media_tools", "warn" if miss else "ok", f"Thiếu {', '.join(miss)}" if miss else "Có ffmpeg, ffprobe, curl",
            "Cài ffmpeg và thêm vào PATH."),
        _mk("voice_pythons", "warn" if no_voice else "ok",
            f"Thiếu {' và '.join(no_voice)}" if no_voice else "Có OmniVoice và Whisper",
            "Cài OmniVoice / Whisper theo RUNBOOK."),
        _mk("comfy", "ok" if comfy_ok else "warn", "ComfyUI sẵn sàng" if comfy_ok else "Thiếu thư mục hoặc Python của ComfyUI",
            "Cài ComfyUI hoặc đặt biến COMFY_DIR."),
        _mk("cv2", "ok" if has_cv2 else "warn",
            "Python của pipeline có cv2" if has_cv2 else "Python của pipeline thiếu cv2",
            "Cài opencv-python vào python của pipeline."),
    ]


def _hf_hub() -> Path:
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    if os.environ.get("HF_HOME"):
        return Path(os.environ["HF_HOME"]) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def run_checks(*, runner=subprocess.run, disk_usage=shutil.disk_usage, mode: str = "cli",
               api_key: str | None = None, verify=None) -> list[Check]:
    checks = _claude_checks(runner, mode, api_key, verify)

    missing = [n for n in SCRIPT_FILES if not (paths.SCRIPTS / n).is_file()]
    checks.append(_mk("scripts", "bad", f"Thiếu script pipeline: {', '.join(missing)}",
                      f"Kiểm tra thư mục {paths.SCRIPTS} có đủ file.") if missing
                  else _mk("scripts", "ok", "Script pipeline đủ"))

    checks.append(_mk("comfy_python", "ok", "Python của ComfyUI có sẵn") if Path(paths.COMFY_PY).is_file()
                  else _mk("comfy_python", "bad", "Không thấy Python của ComfyUI",
                           f"Cài ComfyUI hoặc đặt biến COMFY_DIR; cần có {paths.COMFY_PY}."))

    checks.extend(_pipeline_checks(runner))

    checks.append(_mk("owlv2", "ok", "Model OWLv2 đã có trong cache") if (_hf_hub() / OWL_DIR).is_dir()
                  else _mk("owlv2", "warn", "Chưa có model OWLv2 trong cache",
                           "Lần chạy kiểm tra khung hình đầu tiên sẽ tải model (cần mạng, vài trăm MB)."))

    try:
        probe = Path(paths.DATA_ROOT)
        while not probe.exists() and probe.parent != probe:     # thư mục dữ liệu chưa tạo: đo ổ chứa nó
            probe = probe.parent
        free_gb = disk_usage(probe).free / 2**30
        checks.append(_mk("disk", "warn", f"Ổ đĩa chỉ còn {free_gb:.1f}".replace(".", ",") + " GB trống",
                          f"Dọn ổ đĩa, nên còn trên {MIN_FREE_GB} GB.") if free_gb < MIN_FREE_GB
                      else _mk("disk", "ok", f"Ổ đĩa còn {free_gb:.0f} GB trống"))
    except OSError:
        checks.append(_mk("disk", "warn", "Không đọc được dung lượng ổ đĩa", "Kiểm tra thư mục dữ liệu có tồn tại."))
    return checks
