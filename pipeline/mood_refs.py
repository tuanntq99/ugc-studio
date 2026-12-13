"""Tạo câu mẫu theo cảm xúc cho một giọng (VoxCPM2).

Chạy bằng Python của engine VoxCPM2 (xem gen_voice.py):
  set HF_HUB_OFFLINE=1
  %VOX_PY% -I mood_refs.py --ref-wav ../chars/linh/voice/ref/veo_line_vocals.wav --out <dir> [--seeds 1 2 3 4]
Ra <dir>/<key>/cont_s<n>.wav và <dir>/<key>/text.txt. Bản đã có thì bỏ qua.
Chọn bản tốt nhất: prosody_pick.py (jobs: key, dir=<dir>/<key>, text).
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from moods import MOODS  # noqa: E402
from prosody_trial import load, say  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref-wav", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4])
    a = ap.parse_args()
    m = load()
    for key, mood in MOODS.items():
        d = os.path.join(a.out, key)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "text.txt"), "w", encoding="utf-8") as f:
            f.write(mood["text"])
        for s in a.seeds:
            say(m, os.path.join(d, f"cont_s{s}.wav"), f"({mood['instruct']}){mood['text']}", s,
                reference_wav_path=a.ref_wav)


if __name__ == "__main__":
    main()
