"""Dựng video cuối từ các cảnh đã render: nối cảnh, màu "phone look", phụ đề ASS Karaoke/Tĩnh, SKU PiP, BGM auto-ducking.

Đọc <work>/timeline.json do run_video.py ghi (vẫn tương thích 100% với timeline cũ chưa có render_opts).
"""
import argparse
import json
import os
import subprocess
import textwrap

from PIL import Image, ImageDraw, ImageFont

import pace
import subtitles
from video_enc import video_codec_args

FONT_BOLD = r"C:\Windows\Fonts\arialbd.ttf"   # có đủ dấu tiếng Việt
FONT = r"C:\Windows\Fonts\arial.ttf"
LOOK = "eq=saturation=0.87,unsharp=5:5:0.4:5:5:0,noise=alls=3:allf=t"
VOICE_FX = "aresample=48000,highpass=f=110,lowpass=f=11000,acompressor=threshold=-20dB:ratio=3:attack=5:release=80"


def text_png(text: str, path: str, w: int, size: int, bold: bool, box: bool, wrap: int) -> None:
    font = ImageFont.truetype(FONT_BOLD if bold else FONT, size)
    lines = textwrap.wrap(text, wrap)
    lh = int(size * 1.25)
    pad = size // 2 if box else size // 6
    img = Image.new("RGBA", (w, lh * len(lines) + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if box:
        d.rounded_rectangle([0, 0, w - 1, img.height - 1], radius=pad, fill=(0, 0, 0, 120))
    for i, ln in enumerate(lines):
        tw = d.textlength(ln, font=font)
        xy = ((w - tw) / 2, pad + i * lh)
        if box:
            d.text(xy, ln, font=font, fill=(255, 255, 255, 235))
        else:
            d.text(xy, ln, font=font, fill="white", stroke_width=max(2, size // 12), stroke_fill="black")
    img.save(path)


def _target_size(tl: dict, opts: dict | None) -> tuple[int, int]:
    if isinstance(opts, dict):
        res = opts.get("resolution")
        if res == "1080p":
            return 1080, 1920
        if res == "720p":
            return 720, 1280
    w, h = tl["size"]
    return int(w), int(h)


def assemble(work: str, roomtone: str, out: str) -> None:
    with open(os.path.join(work, "timeline.json"), encoding="utf-8") as f:
        tl = json.load(f)
    opts = tl.get("render_opts") if isinstance(tl.get("render_opts"), dict) else None
    W, H = _target_size(tl, opts)
    shots = tl["shots"]
    total = shots[-1]["start"] + shots[-1]["dur"]
    ov_dir = os.path.join(work, "overlay")
    os.makedirs(ov_dir, exist_ok=True)

    FPS = 24
    n = len(shots)
    # mốc hình tính theo số khung nguyên (không rớt khung lẻ ở trim/xfade): hình mỗi cảnh = [vf[i], vf[i+1])
    vf = [round(s["start"] * FPS) for s in shots] + [round(total * FPS)]
    vs = [f / FPS for f in vf]
    xf_frames = max(1, round(pace.XFADE * FPS))
    xf_dur = xf_frames / FPS
    total = vs[-1]  # độ dài chung của hình và tiếng: nguyên số khung
    inputs, fc = [], []
    for i, s in enumerate(shots):
        inputs += ["-i", s["video"]]
        nf = vf[i + 1] - vf[i] + (xf_frames + 1 if i < n - 1 else 0)  # cảnh trước kéo dài qua vùng hòa
        seg_pad = nf / FPS + 0.1
        fc.append(f"[{i}:v]scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,crop={W}:{H},"
                  f"fps={FPS},setsar=1,trim=start={s.get('vin', 0.0):.3f},setpts=PTS-STARTPTS,"
                  f"tpad=stop_mode=clone:stop_duration={seg_pad:.3f},trim=end_frame={nf},setpts=PTS-STARTPTS,"
                  f"format=yuv420p,settb=1/{FPS}[v{i}]")
    cur = "v0"
    for i in range(1, n):
        fc.append(f"[{cur}][v{i}]xfade=transition=fade:duration={xf_dur:.6f}:offset={vs[i]:.6f}[x{i}]")
        cur = f"x{i}"
    fc.append(f"[{cur}]{LOOK}[base]")

    cur = "base"
    # Nếu có opts.subtitle_style -> dùng ASS Karaoke / Tĩnh chuẩn Safe-Zone; không thì giữ hành vi PNG cũ 100%
    cap_shots = tl.get("captions") or shots
    pngs = []
    if opts is not None:
        sub_style = opts.get("subtitle_style", "karaoke")
        safe_zone = opts.get("safe_zone", "tiktok_shop")
        if sub_style != "off":
            ass_path = subtitles.build_ass(cap_shots, (W, H), style=sub_style, safe_zone=safe_zone,
                                           out_ass=os.path.join(ov_dir, "subs.ass"))
            if ass_path:
                fc.append(f"[{cur}]ass='{subtitles.ffmpeg_filter_path(ass_path)}'[sub]")
                cur = "sub"
    else:
        for s in cap_shots:
            if s.get("caption"):
                p = os.path.join(ov_dir, f"cap_{s['id']}.png")
                text_png(s["caption"], p, W - 80, 46, True, False, 24)
                y = "H*0.08" if s.get("type") == "insert" else "H*0.66"
                pngs.append((p, s["start"], s["start"] + s["dur"], "(W-w)/2", y))

    # Phủ ảnh SKU góc trên trái (PiP) trên các cảnh người nói/hành động nếu bật
    pip_png = tl.get("sku_pip_png")
    if opts and opts.get("sku_pip") and pip_png and os.path.isfile(pip_png):
        spans = [f"between(t,{float(s['start']):.3f},{min(total, float(s['start']) + float(s['dur'])):.3f})"
                 for s in shots if s.get("type") in ("talk", "action", "library")]
        if spans:
            pip_idx = len(shots) + len(pngs)
            # Nằm dưới mép thanh trạng thái trên (H*0.135) và gọn góc trái an toàn
            px, py = round(W * 0.055), round(H * 0.135)
            pngs_pip = (pip_png, spans, str(px), str(py), pip_idx)
        else:
            pngs_pip = None
    else:
        pngs_pip = None

    for k, o in enumerate(tl.get("overlays", [])):
        p = os.path.join(ov_dir, f"ov_{k}.png")
        if o["pos"] == "bottom":
            text_png(o["text"], p, W - 60, 21, False, True, 58)
            pos = ("(W-w)/2", "H-h-46")
        else:
            text_png(o["text"], p, 250, 18, False, True, 30)
            pos = ("W-w-24", "36")
        pngs.append((p, o["from"], min(o["to"], total), *pos))

    n0 = len(shots)
    for k, (p, a, b, x, y) in enumerate(pngs):
        inputs += ["-i", p]
        nxt = f"o{k}"
        fc.append(f"[{cur}][{n0 + k}:v]overlay=x={x}:y={y}:enable='between(t,{a:.3f},{b:.3f})'[{nxt}]")
        cur = nxt

    if pngs_pip is not None:
        pip_path, spans, px, py, _ = pngs_pip
        pip_in = len(inputs) // 2
        inputs += ["-i", pip_path]
        enable_expr = "+".join(spans)
        fc.append(f"[{cur}][{pip_in}:v]overlay=x={px}:y={py}:enable='{enable_expr}'[opip]")
        cur = "opip"

    fc.append(f"[{cur}]fps={FPS},format=yuv420p[vout]")

    # tiếng: từng câu đặt đúng mốc, trộn tiếng phòng + tùy chọn nhạc nền BGM tự hạ nhỏ khi nói (auto-ducking)
    na = len(inputs) // 2
    voices = [s for s in shots if s.get("voice")]
    for j, s in enumerate(voices):
        inputs += ["-i", s["voice"]]
        ms = int(round((s["start"] + s.get("voice_at", 0.0)) * 1000))
        fc.append(f"[{na + j}:a]atrim=start={s.get('ain', 0.0):.3f},asetpts=PTS-STARTPTS,{VOICE_FX},adelay={ms}|{ms}[a{j}]")
    inputs += ["-stream_loop", "-1", "-i", roomtone]
    rt = na + len(voices)
    fc.append(f"[{rt}:a]aresample=48000,aformat=channel_layouts=mono,atrim=0:{total:.6f}[room]")

    bgm_path = tl.get("bgm_path")
    bgm_vol = float(opts.get("bgm_vol", 0.18)) if opts else 0.0
    use_bgm = bool(opts and opts.get("bgm") and bgm_path and os.path.isfile(bgm_path) and bgm_vol > 0)

    if use_bgm:
        bi = rt + 1
        inputs += ["-stream_loop", "-1", "-i", bgm_path]
        fade_out_st = max(0.0, total - 0.6)
        fc.append(
            f"[{bi}:a]aresample=48000,aformat=channel_layouts=mono,atrim=0:{total:.6f},"
            f"afade=t=in:st=0:d=0.4,afade=t=out:st={fade_out_st:.3f}:d=0.6,"
            f"volume={bgm_vol:.3f}[bgm_raw]"
        )
        if voices:
            if len(voices) == 1:
                fc.append("[a0]asplit=2[sp_m][sp_sc]")
            else:
                fc.append("".join(f"[a{j}]" for j in range(len(voices)))
                          + f"amix=inputs={len(voices)}:duration=longest:normalize=0,atrim=0:{total:.6f},asplit=2[sp_m][sp_sc]")
            fc.append("[bgm_raw][sp_sc]sidechaincompress=threshold=0.015:ratio=6:attack=40:release=350:makeup=1[bgm_duck]")
            fc.append(
                f"[sp_m][room][bgm_duck]amix=inputs=3:duration=longest:normalize=0,atrim=0:{total:.6f},"
                f"loudnorm=I=-16:TP=-1.5:LRA=7,aresample=48000,atrim=0:{total:.6f}[aout]"
            )
        else:
            fc.append(
                f"[room][bgm_raw]amix=inputs=2:duration=longest:normalize=0,atrim=0:{total:.6f},"
                f"loudnorm=I=-16:TP=-1.5:LRA=7,aresample=48000,atrim=0:{total:.6f}[aout]"
            )
        ac_args = ["-ac", "2"]
    else:
        fc.append("".join(f"[a{j}]" for j in range(len(voices))) + "[room]"
                  + f"amix=inputs={len(voices) + 1}:duration=longest:normalize=0,atrim=0:{total:.6f},"
                  + f"loudnorm=I=-16:TP=-1.5:LRA=7,aresample=48000,atrim=0:{total:.6f}[aout]")
        ac_args = ["-ac", "1"]

    enc_pref = (opts or {}).get("encoder", "auto")
    v_args = video_codec_args(enc_pref, crf=18, size=(W, H))
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(fc),
                    "-map", "[vout]", "-map", "[aout]", *v_args,
                    "-c:a", "aac", "-b:a", "160k", *ac_args, "-t", f"{total:.6f}", "-movflags", "+faststart", out],
                   check=True)
    print(f"-> {out} ({total:.1f}s, {W}x{H})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("--roomtone", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    assemble(a.work, a.roomtone, a.out)
