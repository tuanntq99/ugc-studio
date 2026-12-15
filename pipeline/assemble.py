"""Dựng video cuối từ các cảnh đã render: nối cảnh, màu "phone look" chung, phụ đề, chữ cảnh báo, track tiếng.

Đọc <work>/timeline.json do run_video.py ghi:
  {"size": [720, 1280], "overlays": [...], "shots": [{"id", "type", "video", "start", "dur",
   "voice", "voice_at", "caption", "vin", "ain"}]}   (vin/ain = bỏ bấy nhiêu giây đầu hình/tiếng; thiếu = 0)
Hình mỗi cảnh giữ khung cuối cho đủ `dur` (clip talk ngắn hơn tiếng 0,1-0,15 s), nối bằng hòa XFADE giây
tại đầu cảnh sau (cảnh trước kéo dài bằng khung cuối) nên mốc hình mỗi cảnh vẫn khớp tiếng.
  python assemble.py ../videos/skn-22s-01/work --roomtone ../chars/linh/voice/ref/veo_roomtone.wav --out final.mp4
"""
import argparse
import json
import os
import subprocess
import textwrap

from PIL import Image, ImageDraw, ImageFont

import pace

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


def assemble(work: str, roomtone: str, out: str) -> None:
    with open(os.path.join(work, "timeline.json"), encoding="utf-8") as f:
        tl = json.load(f)
    W, H = tl["size"]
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

    # chữ: phụ đề từng cảnh + dòng cảnh báo + nhãn AI
    pngs = []
    for s in shots:
        if s.get("caption"):
            p = os.path.join(ov_dir, f"cap_{s['id']}.png")
            text_png(s["caption"], p, W - 80, 46, True, False, 24)
            # cảnh cận sản phẩm: chữ lên trên để không che nhãn thật
            y = "H*0.08" if s["type"] == "insert" else "H*0.66"
            pngs.append((p, s["start"], s["start"] + s["dur"], "(W-w)/2", y))
    for k, o in enumerate(tl.get("overlays", [])):
        p = os.path.join(ov_dir, f"ov_{k}.png")
        if o["pos"] == "bottom":
            text_png(o["text"], p, W - 60, 21, False, True, 58)
            pos = ("(W-w)/2", "H-h-46")
        else:
            text_png(o["text"], p, 250, 18, False, True, 30)
            pos = ("W-w-24", "36")
        pngs.append((p, o["from"], min(o["to"], total), *pos))
    cur = "base"
    n0 = len(shots)
    for k, (p, a, b, x, y) in enumerate(pngs):
        inputs += ["-i", p]
        nxt = f"o{k}"
        fc.append(f"[{cur}][{n0 + k}:v]overlay=x={x}:y={y}:enable='between(t,{a:.3f},{b:.3f})'[{nxt}]")
        cur = nxt
    fc.append(f"[{cur}]fps={FPS},format=yuv420p[vout]")

    # tiếng: từng câu đặt đúng mốc, trộn tiếng phòng chạy suốt, chuẩn hóa -16 LUFS
    na = n0 + len(pngs)
    voices = [s for s in shots if s.get("voice")]
    for j, s in enumerate(voices):
        inputs += ["-i", s["voice"]]
        ms = int(round((s["start"] + s.get("voice_at", 0.0)) * 1000))
        fc.append(f"[{na + j}:a]atrim=start={s.get('ain', 0.0):.3f},asetpts=PTS-STARTPTS,{VOICE_FX},adelay={ms}|{ms}[a{j}]")
    inputs += ["-stream_loop", "-1", "-i", roomtone]
    rt = na + len(voices)
    fc.append(f"[{rt}:a]aresample=48000,atrim=0:{total:.6f}[room]")
    fc.append("".join(f"[a{j}]" for j in range(len(voices))) + "[room]"
              + f"amix=inputs={len(voices) + 1}:duration=longest:normalize=0,atrim=0:{total:.6f},"
              + f"loudnorm=I=-16:TP=-1.5:LRA=7,aresample=48000,atrim=0:{total:.6f}[aout]")

    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", ";".join(fc),
                    "-map", "[vout]", "-map", "[aout]", "-c:v", "libx264", "-crf", "18", "-preset", "medium",
                    "-c:a", "aac", "-b:a", "160k", "-ac", "1", "-t", f"{total:.6f}", "-movflags", "+faststart", out],
                   check=True)
    print(f"-> {out} ({total:.1f}s)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("work")
    ap.add_argument("--roomtone", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    assemble(a.work, a.roomtone, a.out)
