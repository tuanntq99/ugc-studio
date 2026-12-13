"""Chọn bản giọng đọc đúng chữ nhất cho từng câu bằng Whisper.

Chạy bằng Python có faster-whisper (%UGC_WHISPER_PY%):
  "%UGC_WHISPER_PY%" -I pick_voice.py --batch lines.json --dir work/voice
Mỗi <dir>/<id>/cont_s*.wav được chép thành <dir>/<id>.wav (bản tốt nhất); báo cáo ở <dir>/picks.json.
--style lively (mặc định): trong các bản đúng chữ (>= 0,9) và không dài quá "max_s" của câu (nếu có),
  lấy bản giọng lên xuống rộng nhất (cung p10-p90). Thử 2026-12-09: TB 9,4 -> 11,2 cung, cùng số seed.
--style short: cách cũ, đúng chữ trước rồi ngắn hơn.
"""
import argparse
import difflib
import glob
import json
import os
import re
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I bỏ thư mục script khỏi sys.path
import soundfile as sf  # noqa: E402
from faster_whisper import WhisperModel  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
DIGITS = "không một hai ba bốn năm sáu bảy tám chín".split()


def say_number(n: int) -> str:
    """Đọc số < 1000 theo kiểu thường nói (120 -> một trăm hai mươi)."""
    if n < 10:
        return DIGITS[n]
    if n < 100:
        t, u = divmod(n, 10)
        head = "mười" if t == 1 else f"{DIGITS[t]} mươi"
        tail = "" if u == 0 else (" mốt" if u == 1 and t > 1 else " lăm" if u == 5 else f" {DIGITS[u]}")
        return head + tail
    h, r = divmod(n, 100)
    if r == 0:
        return f"{DIGITS[h]} trăm"
    return f"{DIGITS[h]} trăm " + (f"lẻ {DIGITS[r]}" if r < 10 else say_number(r))


# Whisper chép sai dù giọng đọc đúng (người dùng nghe lại 2026-12-10: s7 đọc đúng "giỏ hàng")
ASR_SAME = {"dõi hàng": "giỏ hàng", "gốc trái": "góc trái", "gốc phải": "góc phải"}


def heard_fix(text: str) -> str:
    low = text.lower()
    for wrong, right in ASR_SAME.items():
        low = low.replace(wrong, right)
    return low


def words(text: str) -> list[str]:
    text = re.sub(r"\d+", lambda m: say_number(int(m.group())) if int(m.group()) < 1000 else m.group(), text.lower())
    return re.findall(r"[^\W_]+", text)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", required=True)
    ap.add_argument("--dir", required=True)
    ap.add_argument("--model", default="small")
    ap.add_argument("--style", choices=["lively", "short"], default="lively")
    ap.add_argument("--speed", type=float, default=1.0, help="tăng tốc sau khi chọn (ffmpeg atempo, giữ cao độ)")
    a = ap.parse_args()
    with open(a.batch, encoding="utf-8") as f:
        jobs = json.load(f)
    wm = WhisperModel(a.model, device="cpu", compute_type="int8")
    picks = {}
    for j in jobs:
        want = words(j["text"])
        best = None
        takes = []
        for wav in sorted(glob.glob(os.path.join(a.dir, j["id"], "cont_s*.wav"))):
            segs, _ = wm.transcribe(wav, language="vi", beam_size=5)
            heard = " ".join(s.text.strip() for s in segs)
            sim = difflib.SequenceMatcher(None, want, words(heard_fix(heard))).ratio()
            dur = sf.info(wav).duration / a.speed  # độ dài sau khi tăng tốc
            print(f"{j['id']}/{os.path.basename(wav)}: {sim:.2f} {dur:.2f}s | {heard}", flush=True)
            rng = None
            if a.style == "lively":
                from measure_audio import metrics
                rng = metrics(wav, max(1, len(want)))["pitch_range_semitones_p10_p90"]
                print(f"    lên xuống {rng} cung", flush=True)
            takes.append((round(sim, 2), dur, rng, wav, heard))
        if not takes:
            raise SystemExit(f"{j['id']}: không có file cont_s*.wav")
        if a.style == "short":
            # đúng chữ trước, rồi ngắn hơn (cảnh talk chỉ có 3,24 s)
            t = max(takes, key=lambda t: (t[0], -t[1]))
        else:
            ok = [t for t in takes if t[0] >= 0.9] or [t for t in takes if t[0] == max(x[0] for x in takes)]
            fit = [t for t in ok if not j.get("max_s") or t[1] <= j["max_s"]] or [min(ok, key=lambda t: t[1])]
            t = max(fit, key=lambda t: (t[2], t[0]))
        best = ((t[0], -t[1]), t[3], t[4], t[1])
        out = os.path.join(a.dir, j["id"] + ".wav")
        if abs(a.speed - 1.0) < 1e-6:
            shutil.copy(best[1], out)
        else:
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", best[1], "-filter:a", f"atempo={a.speed}", out],
                           check=True)
        picks[j["id"]] = {"file": os.path.basename(best[1]), "similarity": best[0][0], "seconds": round(best[3], 2),
                          "heard": best[2], "text": j["text"], "style": a.style, "speed": a.speed}
    with open(os.path.join(a.dir, "picks.json"), "w", encoding="utf-8") as f:
        json.dump(picks, f, ensure_ascii=False, indent=1)
    low = [k for k, v in picks.items() if v["similarity"] < 0.9]
    print("Cần nghe lại:", low if low else "không")


if __name__ == "__main__":
    main()
