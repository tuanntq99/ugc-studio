"""Chọn bộ mã hóa video (h264_nvenc GPU hoặc libx264 CPU fallback) kèm kiểm tra thăm dò thực tế."""
import functools
import os
import subprocess

_WIN_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@functools.lru_cache(maxsize=1)
def nvenc_available() -> bool:
    """True nếu ffmpeg có h264_nvenc và GPU encode thử được 1 khung 64x64 không lỗi."""
    try:
        r = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True, text=True, timeout=10, creationflags=_WIN_HIDDEN,
        )
        if r.returncode != 0 or "h264_nvenc" not in (r.stdout or ""):
            return False
        probe = subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=256x256:d=0.08:r=25",
             "-c:v", "h264_nvenc", "-bf", "0", "-pix_fmt", "yuv420p", "-f", "null", "-"],
            capture_output=True, text=True, timeout=15, creationflags=_WIN_HIDDEN,
        )
        return probe.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def resolve_encoder(pref: str = "auto") -> str:
    """Trả về 'h264_nvenc' hoặc 'libx264'. Cho phép ép qua UGC_FFMPEG_ENCODER."""
    env = (os.environ.get("UGC_FFMPEG_ENCODER") or "").strip().lower()
    want = env if env in ("auto", "nvenc", "h264_nvenc", "libx264", "x264") else (pref or "auto").strip().lower()
    if want in ("libx264", "x264"):
        return "libx264"
    if want in ("nvenc", "h264_nvenc"):
        return "h264_nvenc" if nvenc_available() else "libx264"
    return "h264_nvenc" if nvenc_available() else "libx264"


def encoder_label(pref: str = "auto") -> str:
    return resolve_encoder(pref)


def video_codec_args(pref: str = "auto", crf: int = 18, *, size: list[int] | tuple[int, int] | None = None) -> list[str]:
    """Cờ FFmpeg -c:v ... sẵn sàng ghép vào lệnh encode mp4 (khóa -bf 0 giữ chính xác 0 khung trễ)."""
    if size and min(int(size[0]), int(size[1])) < 160:
        # NVENC đòi chiều rộng tối thiểu ~145px -> khung thử nghiệm siêu nhỏ lùi về libx264
        enc = "libx264"
    else:
        enc = resolve_encoder(pref)
    if enc == "h264_nvenc":
        cq = max(16, min(32, int(crf) + 5))
        return [
            "-c:v", "h264_nvenc", "-preset", "p5", "-rc", "vbr",
            "-cq", str(cq), "-b:v", "0", "-bf", "0", "-pix_fmt", "yuv420p",
        ]
    return ["-c:v", "libx264", "-crf", str(int(crf)), "-preset", "medium", "-pix_fmt", "yuv420p"]

