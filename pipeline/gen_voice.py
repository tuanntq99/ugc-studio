"""Giọng Việt bằng VoxCPM2 (Apache 2.0) học ngữ điệu từ một câu mẫu (chế độ continuation).

Chạy bằng Python của engine VoxCPM2 (đường dẫn ở %UGC_VOX_PY%):
  set HF_HUB_OFFLINE=1
  "%UGC_VOX_PY%" -I gen_voice.py ^
      --ref-wav mau.wav --ref-text "lời của câu mẫu" --text "câu cần đọc" --out-dir out --seeds 1 2 3

Ra mỗi seed 2 bản: cont_* (giọng + ngữ điệu của câu mẫu, nên dùng) và clone_* (chỉ giọng, ngữ điệu phẳng hơn).
Chọn bản Whisper chép đúng chữ.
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref-wav", required=True, help="câu mẫu 3-10 s, giọng sạch (vd. stem vocals)")
    ap.add_argument("--ref-text", required=True, help="lời đúng của câu mẫu")
    ap.add_argument("--text", help="một câu; hoặc dùng --batch")
    ap.add_argument("--batch", help='JSON [{"id": "s1", "text": "..."}]: nạp model một lần, mỗi câu ra <out-dir>/<id>/')
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    ap.add_argument("--no-clone", action="store_true", help="bỏ bản clone_*")
    a = ap.parse_args()

    snap = cfg.voxcpm_snapshot()
    m = VoxCPM.from_pretrained(snap, load_denoiser=False, local_files_only=True, optimize=False)
    sr = m.tts_model.sample_rate
    os.makedirs(a.out_dir, exist_ok=True)
    def modes_for(ref_wav: str, ref_text: str) -> dict:
        md = {"cont": dict(prompt_wav_path=ref_wav, prompt_text=ref_text, reference_wav_path=ref_wav)}
        if not a.no_clone:
            md["clone"] = dict(reference_wav_path=ref_wav)
        return md
    if a.batch:
        with open(a.batch, encoding="utf-8") as f:
            jobs = [(os.path.join(a.out_dir, j["id"]), j["text"], j.get("ref_wav") or a.ref_wav,
                     j.get("ref_text") or a.ref_text) for j in json.load(f)]
    else:
        jobs = [(a.out_dir, a.text, a.ref_wav, a.ref_text)]
    for out_dir, text, ref_wav, ref_text in jobs:
        modes = modes_for(ref_wav, ref_text)
        os.makedirs(out_dir, exist_ok=True)
        for seed in a.seeds:
            for mode, kw in modes.items():
                name = f"{mode}_s{seed}.wav"
                if os.path.exists(os.path.join(out_dir, name)):
                    continue
                torch.manual_seed(seed)
                t = time.time()
                wav = m.generate(text=text, cfg_value=2.0, inference_timesteps=10, **kw)
                sf.write(os.path.join(out_dir, name), wav, sr)
                print(f"{os.path.basename(out_dir)}/{name}: {len(wav) / sr:.2f}s trong {time.time() - t:.1f}s", flush=True)


if __name__ == "__main__":
    main()
