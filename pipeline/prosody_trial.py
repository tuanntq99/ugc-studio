"""Thử nghiệm ngữ điệu (1 lần): câu mẫu theo cảm xúc + lời văn nói + chọn bản sống nhất.

Chạy bằng Python của engine VoxCPM2 (xem gen_voice.py):
  set HF_HUB_OFFLINE=1
  %VOX_PY% -I prosody_trial.py refs  --char-ref ../chars/linh/voice/ref/veo_line_vocals.wav --out ../chars/linh/voice/prosody/refs
  %VOX_PY% -I prosody_trial.py lines --plan ../chars/linh/voice/prosody/plan.json --out ../chars/linh/voice/prosody
refs : giọng Linh (reference_wav) + chỉ dẫn cảm xúc "(…)" -> mỗi kiểu nhiều seed, chấm bằng prosody_pick.py.
lines: đọc từng câu ở chế độ continuation với câu mẫu của biến thể (V1: theo cảm xúc, V2: câu mẫu cũ).
"""
import argparse
import glob
import json
import os
import sys
import time

import soundfile as sf
import torch
from voxcpm import VoxCPM

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402

MOODS = {
    "hoi": ("curious, playful young woman, rising questioning tone, lively",
            "Ủa, cái này là gì vậy ta? Chị em có ai biết không nè?"),
    "haohung": ("excited, cheerful young woman, energetic, big smile, bright voice",
                "Trời ơi, xinh quá trời luôn á! Mình mê cái này lắm nha!"),
    "nhonhe": ("warm, gentle young woman, intimate, explaining slowly and softly",
               "Nè, lật ra sau coi nè, trên nhãn ghi rõ ràng lắm luôn."),
    "chot": ("urgent, persuasive young woman, upbeat, emphatic",
             "Nhanh tay lên nha, bấm giỏ hàng liền đi, kẻo hết á!"),
}


def load():
    snap = cfg.voxcpm_snapshot()
    return VoxCPM.from_pretrained(snap, load_denoiser=False, local_files_only=True, optimize=False)


def say(m, out, text, seed, **kw):
    if os.path.exists(out):
        return
    torch.manual_seed(seed)
    t = time.time()
    wav = m.generate(text=text, cfg_value=2.0, inference_timesteps=10, retry_badcase=False, **kw)
    sf.write(out, wav, m.tts_model.sample_rate)
    print(f"{out}: {len(wav) / m.tts_model.sample_rate:.2f}s trong {time.time() - t:.1f}s", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["refs", "lines"])
    ap.add_argument("--char-ref")
    ap.add_argument("--plan")
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4])
    ap.add_argument("--lines", default="lines", help="lines: khóa danh sách câu trong plan.json (mặc định lines)")
    ap.add_argument("--variant", nargs="+", help="lines: chỉ chạy các biến thể này (mặc định: tất cả)")
    a = ap.parse_args()
    m = load()
    if a.cmd == "refs":
        for mood, (ctl, text) in MOODS.items():
            d = os.path.join(a.out, mood)
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "text.txt"), "w", encoding="utf-8") as f:
                f.write(text)
            for s in a.seeds:
                say(m, os.path.join(d, f"cont_s{s}.wav"), f"({ctl}){text}", s, reference_wav_path=a.char_ref)
        return
    with open(a.plan, encoding="utf-8") as f:
        plan = json.load(f)
    for var, cfg in plan["variants"].items():
        if a.variant and var not in a.variant:
            continue
        for line in plan[a.lines]:
            ref = cfg["refs"].get(line["mood"], cfg["refs"].get("*"))
            d = os.path.join(a.out, var, line["id"])
            os.makedirs(d, exist_ok=True)
            for s in a.seeds:
                say(m, os.path.join(d, f"cont_s{s}.wav"), line["text"], s,
                    prompt_wav_path=ref["wav"], prompt_text=ref["text"], reference_wav_path=ref["wav"])


if __name__ == "__main__":
    main()
