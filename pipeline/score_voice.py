"""Chấm các bản giọng: Whisper đúng chữ + biên độ cao độ + tốc độ, xếp hạng và chép 3 bản tốt nhất để nghe.

Chạy bằng Python có faster-whisper, torchaudio (%UGC_WHISPER_PY%):
  "%UGC_WHISPER_PY%" -I score_voice.py ^
      --dir ../chars/linh/voice/design --text "câu tiếng Việt" [--glob "design_s*.wav"]
Ghi <dir>/scores.json và <dir>/top1.wav, top2.wav, top3.wav.
Đạt khi: Whisper giống >= 0,9; cao độ p10-p90 >= 10 cung (Veo 11,5; clone thường 4-6); 3,2-4,2 chữ/s.
"""
import argparse
import difflib
import glob
import json
import os
import shutil
import sys

from faster_whisper import WhisperModel

from measure_audio import metrics
from pick_voice import words

sys.stdout.reconfigure(encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--text", required=True)
    ap.add_argument("--glob", default="design_s*.wav")
    ap.add_argument("--model", default="small")
    a = ap.parse_args()

    want = words(a.text)
    wm = WhisperModel(a.model, device="cpu", compute_type="int8")
    rows = []
    for wav in sorted(glob.glob(os.path.join(a.dir, a.glob))):
        segs, _ = wm.transcribe(wav, language="vi", beam_size=5)
        heard = " ".join(s.text.strip() for s in segs)
        sim = round(difflib.SequenceMatcher(None, want, words(heard)).ratio(), 2)
        m = metrics(wav, len(want))
        ok = bool(sim >= 0.9 and m["pitch_range_semitones_p10_p90"] >= 10 and 3.2 <= m["words_per_s"] <= 4.2)
        rows.append({"file": os.path.basename(wav), "pass": ok, "similarity": sim,
                     "pitch_range": m["pitch_range_semitones_p10_p90"], "words_per_s": m["words_per_s"],
                     "speech_s": m["speech_s"], "f0_median_hz": m["f0_median_hz"], "heard": heard})
        print(f"{rows[-1]['file']}: {'ĐẠT' if ok else '   '} giống {sim:.2f} | cao độ {m['pitch_range_semitones_p10_p90']} cung"
              f" | {m['words_per_s']} chữ/s | f0 {m['f0_median_hz']:.0f} Hz | {heard}", flush=True)
    # đạt trước, rồi đúng chữ, rồi ngữ điệu rộng
    rows.sort(key=lambda r: (r["pass"], r["similarity"] >= 0.9, r["pitch_range"]), reverse=True)
    with open(os.path.join(a.dir, "scores.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=1)
    for i, r in enumerate(rows[:3], 1):
        shutil.copy(os.path.join(a.dir, r["file"]), os.path.join(a.dir, f"top{i}.wav"))
    print("Đạt:", sum(r["pass"] for r in rows), "/", len(rows), "| top:", [r["file"] for r in rows[:3]])


if __name__ == "__main__":
    main()
