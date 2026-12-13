"""Tạo giọng mới bằng mô tả (VoxCPM2 voice design), nhiều seed, để chọn làm câu mẫu ngữ điệu cho nhân vật.

Chạy bằng Python của engine VoxCPM2 (giống gen_voice.py):
  set HF_HUB_OFFLINE=1
  "%UGC_VOX_PY%" -I design_voice.py ^
      --desc "A young Vietnamese woman ..." --text "câu tiếng Việt" --seeds 1-16 --out-dir ../chars/linh/voice/design
Ra <out-dir>/design_s<seed>.wav. Chấm và xếp hạng bằng score_voice.py.
"""
import argparse
import glob
import os
import sys
import time

import soundfile as sf
import torch
from voxcpm import VoxCPM

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402


def seeds_of(s: str) -> list[int]:
    if "-" in s:
        a, b = s.split("-")
        return list(range(int(a), int(b) + 1))
    return [int(x) for x in s.split(",")]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--desc", required=True, help="mô tả giọng (tiếng Anh), đặt trong ngoặc trước câu")
    ap.add_argument("--text", required=True)
    ap.add_argument("--seeds", default="1-16", help="vd. 1-16 hoặc 1,5,9")
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()

    snap = cfg.voxcpm_snapshot()
    m = VoxCPM.from_pretrained(snap, load_denoiser=False, local_files_only=True, optimize=False)
    sr = m.tts_model.sample_rate
    os.makedirs(a.out_dir, exist_ok=True)
    for seed in seeds_of(a.seeds):
        out = os.path.join(a.out_dir, f"design_s{seed}.wav")
        if os.path.exists(out):
            continue
        torch.manual_seed(seed)
        t = time.time()
        wav = m.generate(text=f"({a.desc}){a.text}", cfg_value=2.0, inference_timesteps=10)
        sf.write(out, wav, sr)
        print(f"design_s{seed}.wav: {len(wav) / sr:.2f}s trong {time.time() - t:.1f}s", flush=True)


if __name__ == "__main__":
    main()
