"""Nội suy khung hình (16 fps -> 24/25 fps) cho cảnh hành động: ưu tiên RIFE GPU, dự phòng FFmpeg nhanh hoặc minterpolate."""
from __future__ import annotations

import glob
import math
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import cfg
from video_enc import video_codec_args

_WIN_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
MODES = ("auto", "rife", "ffmpeg_fast", "minterpolate")


def find_rife_binary() -> tuple[Path, Path] | tuple[None, None]:
    """Tìm (rife-ncnn-vulkan.exe, model_dir) trong cfg.models_dir()/rife hoặc PATH."""
    env_bin = os.environ.get("UGC_RIFE_BIN")
    candidates: list[Path] = []
    if env_bin:
        candidates.append(Path(env_bin))
    rife_root = Path(cfg.models_dir()) / "rife"
    if rife_root.is_dir():
        candidates.append(rife_root / "rife-ncnn-vulkan.exe")
        candidates.extend(sorted(rife_root.glob("*/rife-ncnn-vulkan.exe")))
    which_exe = shutil.which("rife-ncnn-vulkan")
    if which_exe:
        candidates.append(Path(which_exe))

    for exe in candidates:
        if exe and exe.is_file():
            for model_name in ("rife-v4.6", "rife-v4", "rife-v3.1", "rife-v2.3"):
                mdir = exe.parent / model_name
                if mdir.is_dir():
                    return exe, mdir
            return exe, exe.parent / "rife-v4.6"
    return None, None


def _count_frames(path: str) -> int:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
             "-show_entries", "stream=nb_read_frames", "-of", "csv=p=0", path],
            capture_output=True, text=True, check=True, timeout=30, creationflags=_WIN_HIDDEN,
        ).stdout.strip()
        return max(1, int(out.splitlines()[0]))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return 0


def _run_rife(src_mp4: str, dst_mp4: str, target_fps: int, seconds: float, encoder: str) -> None:
    exe, model_dir = find_rife_binary()
    if not exe or not model_dir or not model_dir.is_dir():
        raise FileNotFoundError("Thiếu rife-ncnn-vulkan.exe hoặc thư mục model rife-v4.6")

    need_frames = max(2, math.ceil(float(seconds) * int(target_fps)))
    with tempfile.TemporaryDirectory() as td:
        in_dir = os.path.join(td, "in")
        out_dir = os.path.join(td, "out")
        os.makedirs(in_dir, exist_ok=True)
        os.makedirs(out_dir, exist_ok=True)
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", src_mp4, "-q:v", "2", os.path.join(in_dir, "%05d.png")],
            check=True, timeout=60, creationflags=_WIN_HIDDEN,
        )
        in_count = len(glob.glob(os.path.join(in_dir, "*.png")))
        if in_count < 2:
            raise RuntimeError("Clip đầu vào quá ngắn (<2 khung)")
        target_n = max(in_count, need_frames + 2)
        subprocess.run(
            [str(exe), "-i", in_dir, "-o", out_dir, "-n", str(target_n), "-m", str(model_dir), "-f", "%08d.png"],
            check=True, capture_output=True, text=True, timeout=180, creationflags=_WIN_HIDDEN,
        )
        out_pngs = sorted(glob.glob(os.path.join(out_dir, "*.png")))
        if len(out_pngs) < 2:
            raise RuntimeError("RIFE không xuất khung nào")
        actual_fps = max(1.0, len(out_pngs) / max(0.1, float(seconds)))
        # Ghép bằng fps tương ứng hoặc resample chuẩn về target_fps đúng độ dài seconds
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-framerate", f"{target_fps}", "-i", os.path.join(out_dir, "%08d.png"),
             "-t", f"{float(seconds):.3f}", "-an", *video_codec_args(encoder, crf=16), "-movflags", "+faststart", dst_mp4],
            check=True, timeout=90, creationflags=_WIN_HIDDEN,
        )


def interpolate_video(
    src_mp4: str,
    dst_mp4: str,
    target_fps: int,
    seconds: float,
    *,
    mode: str = "auto",
    encoder: str = "auto",
) -> str:
    """Nội suy src_mp4 -> dst_mp4 tại target_fps, trả về chế độ thực tế đã dùng."""
    want = (os.environ.get("UGC_INTERP_MODE") or mode or "auto").strip().lower()
    if want not in MODES:
        want = "auto"

    os.makedirs(os.path.dirname(os.path.abspath(dst_mp4)), exist_ok=True)

    if want in ("auto", "rife"):
        exe, model_dir = find_rife_binary()
        if exe and model_dir and model_dir.is_dir():
            try:
                _run_rife(src_mp4, dst_mp4, target_fps, seconds, encoder)
                return "rife"
            except Exception:
                if want == "rife":
                    # RIFE được yêu cầu rõ mà chạy lỗi -> vẫn fallback để không làm chết render
                    pass

    if want == "minterpolate":
        vf = f"minterpolate=fps={int(target_fps)}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", src_mp4, "-vf", vf, "-t", f"{float(seconds):.3f}",
             "-an", *video_codec_args(encoder, crf=16), "-movflags", "+faststart", dst_mp4],
            check=True, timeout=240, creationflags=_WIN_HIDDEN,
        )
        return "minterpolate"

    vf = f"framerate=fps={int(target_fps)}:interp_start=0:interp_end=255:scene=100"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-i", src_mp4, "-vf", vf, "-t", f"{float(seconds):.3f}",
         "-an", *video_codec_args(encoder, crf=16), "-movflags", "+faststart", dst_mp4],
        check=True, timeout=90, creationflags=_WIN_HIDDEN,
    )
    return "ffmpeg_fast"

