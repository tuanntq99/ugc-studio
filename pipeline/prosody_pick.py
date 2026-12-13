"""Chấm và chọn bản "sống" nhất: trong các bản Whisper chép đúng (>= 0,9), lấy bản biên độ cao độ rộng nhất.

Chạy bằng Python có faster-whisper, torchaudio (%UGC_WHISPER_PY%):
  %PY% -I prosody_pick.py --jobs jobs.json --out report.json
jobs.json: [{"key": "V1/s1", "dir": "...", "text": "lời đúng"}]
--pick-dir: chép bản chọn thành <pick-dir>/<key>.wav (không bao giờ ghi vào thư mục nguồn). In bảng: đúng chữ, giây, cung p10-p90, độ lệch cung, độ động dB, cao độ trung vị.
"""
import argparse
import difflib
import glob
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from faster_whisper import WhisperModel  # noqa: E402

from measure_audio import metrics
from pick_voice import heard_fix, words

sys.stdout.reconfigure(encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--pick-dir", help="chép bản chọn vào đây, tên <key>.wav")
    a = ap.parse_args()
    with open(a.jobs, encoding="utf-8") as f:
        jobs = json.load(f)
    wm = WhisperModel("small", device="cpu", compute_type="int8")
    rep = {}
    for j in jobs:
        want = words(j["text"])
        takes = []
        files = sorted(glob.glob(os.path.join(j["dir"], "cont_s*.wav"))) or [j["dir"] + ".wav"]
        for wav in files:
            segs, _ = wm.transcribe(wav, language="vi", beam_size=5)
            heard = " ".join(s.text.strip() for s in segs)
            sim = difflib.SequenceMatcher(None, want, words(heard_fix(heard))).ratio()
            mt = metrics(wav, len(want))
            takes.append({"file": os.path.basename(wav), "sim": round(sim, 2), "heard": heard,
                          "sec": mt["speech_s"], "range": mt["pitch_range_semitones_p10_p90"],
                          "std": mt["pitch_std_semitones"], "dyn": mt["loudness_dynamic_db_p95_p50"],
                          "f0": mt["f0_median_hz"]})
        ok = [t for t in takes if t["sim"] >= 0.9] or takes
        best = max(ok, key=lambda t: (t["range"], t["std"]))
        if a.pick_dir:  # chép ra thư mục riêng, không đè file của video
            os.makedirs(a.pick_dir, exist_ok=True)
            shutil.copy(os.path.join(j["dir"], best["file"]), os.path.join(a.pick_dir, j["key"].replace("/", "_") + ".wav"))
        rep[j["key"]] = {"best": best, "takes": takes, "n_ok": sum(t["sim"] >= 0.9 for t in takes)}
        b = best
        print(f"{j['key']:12} {b['file']:12} đúng {b['sim']:.2f} ({rep[j['key']]['n_ok']}/{len(takes)})  "
              f"{b['sec']:.2f}s  {b['range']:5.1f} cung  std {b['std']:.2f}  dyn {b['dyn']:.1f}  f0 {b['f0']:.0f}  | {b['heard']}",
              flush=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
