"""Render cảnh B-roll cận sản phẩm (clip quay sẵn tắt tiếng hoặc SKU Motion Showcase 1080p) & thẻ SKU PiP."""
from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from video_enc import video_codec_args

_WIN_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FPS = 24


def _probe_duration(path: str) -> float:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
            capture_output=True, text=True, check=True, timeout=15, creationflags=_WIN_HIDDEN,
        ).stdout.strip()
        return max(0.0, float(out.splitlines()[0]))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return 0.0


def render_broll_clip(
    src_mp4: str,
    dur: float,
    size: list[int] | tuple[int, int],
    out: str,
    *,
    encoder: str = "auto",
) -> None:
    """Chuẩn hóa clip B-roll cận sản phẩm: tắt âm gốc, cắt/lặp cho khớp `dur`, scale+crop về W×H @24fps."""
    W, H = int(size[0]), int(size[1])
    dur = max(0.5, float(dur))
    src_dur = _probe_duration(src_mp4)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    inp = ["-stream_loop", "-1", "-i", src_mp4] if (src_dur > 0 and src_dur + 0.05 < dur) else ["-i", src_mp4]
    vf = f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},fps={FPS},setsar=1,format=yuv420p"
    cmd = [
        "ffmpeg", "-v", "error", "-y", *inp,
        "-vf", vf, "-t", f"{dur:.3f}", "-an",
        *video_codec_args(encoder, crf=17, size=(W, H)), "-movflags", "+faststart", out,
    ]
    subprocess.run(cmd, check=True, timeout=120, creationflags=_WIN_HIDDEN)


def _compose_showcase_canvas(sku_img: str, out_png: str, W: int, H: int) -> None:
    """Tạo ảnh nền studio độ phân giải 1.5x để zoompan sắc nét, giữ nguyên nhãn SKU thật."""
    SW, SH = round(W * 1.35), round(H * 1.35)
    im = Image.open(sku_img).convert("RGBA")

    # Nền: lấy chính sản phẩm phóng to mờ + phủ lớp kem dịu hợp palette ấm
    bg = im.resize((SW, SH), Image.Resampling.LANCZOS).convert("RGB")
    bg = bg.filter(ImageFilter.GaussianBlur(radius=max(18, SW // 32)))
    tint = Image.new("RGB", (SW, SH), (246, 238, 232))
    canvas = Image.blend(bg, tint, 0.58).convert("RGBA")

    # Thẻ trung tâm nổi nhẹ phía trên vùng giỏ hàng TikTok Shop (tâm đặt ở 43% chiều cao)
    card_w = round(SW * 0.72)
    card_h = round(SH * 0.44)
    cx = (SW - card_w) // 2
    cy = round(SH * 0.21)

    shadow = Image.new("RGBA", (SW, SH), (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle([cx, cy + 10, cx + card_w, cy + card_h + 10], radius=max(24, SW // 36), fill=(35, 22, 30, 52))
    shadow = shadow.filter(ImageFilter.GaussianBlur(radius=16))
    canvas = Image.alpha_composite(canvas, shadow)

    card = Image.new("RGBA", (SW, SH), (0, 0, 0, 0))
    cd = ImageDraw.Draw(card)
    cd.rounded_rectangle(
        [cx, cy, cx + card_w, cy + card_h],
        radius=max(24, SW // 36),
        fill=(255, 255, 255, 245),
        outline=(235, 220, 210, 255),
        width=max(2, SW // 400),
    )
    canvas = Image.alpha_composite(canvas, card)

    # Fit ảnh SKU vào trong thẻ trung tâm (không méo tỷ lệ)
    pad = round(card_w * 0.08)
    avail_w = card_w - 2 * pad
    avail_h = card_h - 2 * pad
    scale = min(avail_w / max(1, im.width), avail_h / max(1, im.height))
    nw, nh = max(1, round(im.width * scale)), max(1, round(im.height * scale))
    sku_resized = im.resize((nw, nh), Image.Resampling.LANCZOS)
    ox = cx + (card_w - nw) // 2
    oy = cy + (card_h - nh) // 2
    canvas.paste(sku_resized, (ox, oy), sku_resized)
    canvas.convert("RGB").save(out_png, quality=95)


def render_sku_showcase(
    sku_img: str,
    dur: float,
    size: list[int] | tuple[int, int],
    out: str,
    *,
    move: str = "zoom_in",
    encoder: str = "auto",
) -> None:
    """Dựng clip chuyển động 1080p từ ảnh SKU sạch (0s GPU, không cần clip/người thật)."""
    W, H = int(size[0]), int(size[1])
    dur = max(0.5, float(dur))
    n = max(12, round(dur * FPS))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        still = os.path.join(td, "showcase.png")
        _compose_showcase_canvas(sku_img, still, W, H)
        denom = max(1, n - 1)
        if move == "zoom_out":
            z = f"1.09-0.09*on/{denom}"
            x = "iw/2-(iw/zoom/2)"
        elif move == "pan":
            z = "1.07"
            x = f"(iw-iw/zoom)*0.25 + (iw-iw/zoom)*0.5*(on/{denom})"
        elif move == "hold":
            z = "1.02"
            x = "iw/2-(iw/zoom/2)"
        else:
            z = f"1+0.09*on/{denom}"
            x = "iw/2-(iw/zoom/2)"
        vf = (
            f"zoompan=z='{z}':x='{x}':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{H}:fps={FPS},"
            f"setsar=1,format=yuv420p"
        )
        cmd = [
            "ffmpeg", "-v", "error", "-y", "-i", still,
            "-vf", vf, "-frames:v", str(n), "-an",
            *video_codec_args(encoder, crf=17, size=(W, H)), "-movflags", "+faststart", out,
        ]
        subprocess.run(cmd, check=True, timeout=120, creationflags=_WIN_HIDDEN)


def build_pip_card(sku_img: str, out_png: str, canvas_w: int = 1080) -> str:
    """Tạo thẻ ảnh SKU vuông bo góc nền trắng sạch để phủ PiP ở góc trên trái."""
    card_s = max(140, round(int(canvas_w) * 0.23))
    radius = max(16, card_s // 10)
    card = Image.new("RGBA", (card_s, card_s), (0, 0, 0, 0))
    d = ImageDraw.Draw(card)
    d.rounded_rectangle(
        [0, 0, card_s - 1, card_s - 1],
        radius=radius,
        fill=(255, 255, 255, 242),
        outline=(232, 214, 206, 255),
        width=max(2, card_s // 80),
    )
    im = Image.open(sku_img).convert("RGBA")
    pad = max(10, card_s // 10)
    avail = card_s - 2 * pad
    scale = min(avail / max(1, im.width), avail / max(1, im.height))
    nw, nh = max(1, round(im.width * scale)), max(1, round(im.height * scale))
    im_r = im.resize((nw, nh), Image.Resampling.LANCZOS)
    card.paste(im_r, ((card_s - nw) // 2, (card_s - nh) // 2), im_r)
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    card.save(out_png)
    return out_png

