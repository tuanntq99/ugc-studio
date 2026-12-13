"""Chuẩn bị giọng mẫu (câu mẫu 5-12 s) cho VoxCPM2 mà không cần tự tạo giọng bằng voice design.

Ba nguồn:
  import  file có sẵn (wav, mp3, m4a, ogg, flac, mp4...; ffmpeg đọc được là dùng được)
  record  thu trực tiếp từ mic (ffmpeg dshow, không cần cài thêm gói)
  preset  chọn giọng có sẵn: thư viện voices/ của dự án hoặc hồ sơ giọng trong kho giọng ngoài (OmniVoice db)

Mọi giọng lưu vào thư viện chung voices/<name>.wav + <name>.json để nhân vật khác dùng lại.
Thêm --char <id> --apply thì ghi luôn vào chars/<id>/char.json (voice.ref_wav, ref_text; bản cũ vào voice.history).

Chạy bằng Python có faster-whisper (%UGC_WHISPER_PY%):
  set PY=%UGC_WHISPER_PY%
  %PY% voice_ref.py import --file giong.mp3 --name lan-hn --consent file:consent/lan.pdf [--start 3 --end 15]
  %PY% voice_ref.py devices
  %PY% voice_ref.py record --name toi-hn --consent self --seconds 15 [--device "Microphone (USB Audio Device)"]
  %PY% voice_ref.py preset --list
  %PY% voice_ref.py preset --pick linh-veo --char linh --apply

--consent bắt buộc với import/record (giọng người thật phải có đồng ý):
  self              giọng của chính người dùng máy
  file:<đường dẫn>  bản đồng ý có chữ ký của người được thu
  synthetic:<nguồn> giọng do AI tạo (vd synthetic:veo, synthetic:voxcpm-design, synthetic:fpt-tts)
  licensed:<ghi chú> giọng mua có giấy phép dùng cho AI
Sau khi chọn giọng: thử 7 câu thật bằng gen_voice.py + pick_voice.py trước khi dùng cho video.
"""
import argparse
import datetime
import glob
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile

import numpy as np
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = cfg.data_root()
LIB = os.path.join(ROOT, "voices")
VS_DB = os.path.expandvars(r"%APPDATA%\OmniVoice\omnivoice.db")
SR = 24000
MIN_S, MAX_S = 5.0, 12.0
READ_ALOUD = ("Hôm nay mình chia sẻ với mọi người một món mình thích lắm nè. "
              "Mình dùng được gần một tháng rồi, thấy da đẹp lên thấy rõ luôn á. "
              "Mọi người xem thử nha, có gì thắc mắc thì để lại bình luận cho mình nhé!")


def ffmpeg(*args: str) -> str:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-v", "error", "-y", *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        sys.exit(f"ffmpeg lỗi: {r.stderr.strip()[-400:]}")
    return r.stderr


def clean(src: str, dst: str, start: float | None = None, end: float | None = None) -> None:
    """Mono 24 kHz, lọc ù dưới 70 Hz, cắt khoảng lặng hai đầu, chuẩn hóa âm lượng."""
    cut = (["-ss", str(start)] if start is not None else []) + (["-to", str(end)] if end is not None else [])
    trim = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.15"
    ffmpeg(*cut, "-i", src, "-vn", "-ac", "1", "-ar", str(SR),
           "-af", f"highpass=f=70,{trim},areverse,{trim},areverse,loudnorm=I=-20:TP=-2:LRA=11",
           "-ar", str(SR), "-c:a", "pcm_s16le", dst)


def transcribe(wav: str):
    from faster_whisper import WhisperModel
    wm = WhisperModel("small", device="cpu", compute_type="int8")
    segs, _ = wm.transcribe(wav, language="vi", beam_size=5, vad_filter=True)
    return [s for s in segs if s.text.strip()]


def pick_window(segs) -> tuple[float, float, list]:
    """Chọn chuỗi câu liền nhau dài nhất mà vẫn <= MAX_S (ưu tiên >= MIN_S)."""
    best = (0.0, 0.0, [])
    for i in range(len(segs)):
        for j in range(i, len(segs)):
            a, b = segs[i].start, segs[j].end
            if b - a > MAX_S:
                break
            if b - a > best[1] - best[0]:
                best = (a, b, segs[i:j + 1])
    return best


def checks(wav: str, segs) -> list[str]:
    x, sr = sf.read(wav)
    dur = len(x) / sr
    warn = []
    if dur < 4:
        warn.append(f"ngắn ({dur:.1f}s), nên 5-12 s")
    if np.mean(np.abs(x) > 0.98) > 0.001:
        warn.append("có đoạn bị rè/vỡ tiếng (clipping)")
    fr = np.lib.stride_tricks.sliding_window_view(x, 960)[::480]
    db = 20 * np.log10(np.sqrt((fr ** 2).mean(axis=1)) + 1e-9)
    floor, speech = np.percentile(db, 10), np.percentile(db, 90)
    if speech - floor < 25:
        warn.append(f"ồn: giọng chỉ to hơn nền {speech - floor:.0f} dB (nên >= 25)")
    if segs and min(s.avg_logprob for s in segs) < -0.8:
        warn.append("Whisper không chắc đoạn này, kiểm lại lời")
    return warn


def check_consent(c: str | None) -> str:
    if not c:
        sys.exit("Thiếu --consent (self | file:<đường dẫn> | synthetic:<nguồn> | licensed:<ghi chú>).")
    if c.startswith("file:") and not os.path.exists(c[5:]):
        sys.exit(f"Không thấy bản đồng ý: {c[5:]}")
    if c != "self" and not re.match(r"(file|synthetic|licensed):.+", c):
        sys.exit("--consent không hợp lệ.")
    return c


def save(raw: str, name: str, source: str, consent: str, text: str | None,
         start: float | None = None, end: float | None = None) -> dict:
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", name):
        sys.exit("--name chỉ dùng chữ thường không dấu, số, - và _")
    os.makedirs(LIB, exist_ok=True)
    out = os.path.join(LIB, f"{name}.wav")
    if os.path.exists(out):
        sys.exit(f"Đã có {out}; chọn tên khác.")
    with tempfile.TemporaryDirectory() as tmp:
        full = os.path.join(tmp, "full.wav")
        clean(raw, full, start, end)
        segs = transcribe(full)
        a, b, use = 0.0, sf.info(full).duration, segs
        if b > MAX_S + 0.5 and segs:
            a, b, use = pick_window(segs)
            if b - a < MIN_S:
                print(f"Cảnh báo: không có đoạn liền nào 5-12 s, lấy đoạn dài nhất {b - a:.1f}s")
            ffmpeg("-ss", f"{max(a - 0.1, 0):.2f}", "-to", f"{b + 0.15:.2f}", "-i", full, "-c:a", "pcm_s16le", out)
            use = transcribe(out)
        else:
            shutil.copyfile(full, out)
    heard = " ".join(s.text.strip() for s in use)
    meta = {
        "name": name, "wav": os.path.relpath(out, ROOT).replace("\\", "/"),
        "ref_text": text or heard, "text_from": "user" if text else "whisper (cần nghe lại và sửa nếu sai)",
        "duration_s": round(sf.info(out).duration, 2), "source": source, "consent": consent,
        "warnings": checks(out, use), "created": datetime.date.today().isoformat(),
    }
    with open(os.path.join(LIB, f"{name}.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f"Đã lưu {meta['wav']} ({meta['duration_s']}s)\nLời: {meta['ref_text']}  [{meta['text_from']}]")
    for w in meta["warnings"]:
        print("Cảnh báo:", w)
    return meta


def apply(meta: dict, char: str) -> None:
    p = os.path.join(ROOT, "chars", char, "char.json")
    with open(p, encoding="utf-8") as f:
        c = json.load(f)
    v = c.setdefault("voice", {})
    if v.get("ref_wav"):
        v.setdefault("history", []).append({"ref_wav": v["ref_wav"], "ref_text": v.get("ref_text", ""),
                                            "until": datetime.date.today().isoformat()})
    v["ref_wav"], v["ref_text"], v["ref_consent"] = meta["wav"], meta["ref_text"], meta["consent"]
    with open(p, "w", encoding="utf-8") as f:
        json.dump(c, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"Đã ghi vào {os.path.relpath(p, ROOT)}: voice.ref_wav = {meta['wav']}")


def audio_devices() -> list[str]:
    r = subprocess.run(["ffmpeg", "-hide_banner", "-list_devices", "true", "-f", "dshow", "-i", "dummy"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return re.findall(r'"([^"]+)" \(audio\)', r.stderr)


def vs_profiles() -> list[dict]:
    if not os.path.exists(VS_DB):
        return []
    con = sqlite3.connect(f"file:{VS_DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = con.execute("select id, name, ref_audio_path, ref_text, kind, is_demo, verified_own_voice, "
                       "consent_basis from voice_profiles").fetchall()
    out = []
    for r in rows:
        path = r["ref_audio_path"] or ""
        if path and not os.path.isabs(path):
            path = os.path.join(os.path.dirname(VS_DB), "voices", path)
        if os.path.exists(path):
            basis = r["consent_basis"] or ("self" if r["verified_own_voice"] else "")
            if r["kind"] == "design" and not basis:
                basis = "synthetic:voicestudio-design"
            out.append({"id": f"vs:{r['id']}", "name": r["name"], "wav": path, "ref_text": r["ref_text"] or "",
                        "consent": basis, "demo": bool(r["is_demo"])})
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--char", help="id nhân vật (chars/<id>/char.json)")
    common.add_argument("--apply", action="store_true", help="ghi giọng này vào char.json")
    common.add_argument("--text", help="lời đúng của đoạn mẫu (bỏ trống thì Whisper tự chép)")

    p = sub.add_parser("import", parents=[common])
    p.add_argument("--file", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--consent")
    p.add_argument("--start", type=float)
    p.add_argument("--end", type=float)

    sub.add_parser("devices")
    p = sub.add_parser("record", parents=[common])
    p.add_argument("--name", required=True)
    p.add_argument("--consent")
    p.add_argument("--seconds", type=int, default=15)
    p.add_argument("--device", help="tên mic (xem lệnh devices); bỏ trống thì lấy mic thật đầu tiên")

    p = sub.add_parser("preset", parents=[common])
    p.add_argument("--list", action="store_true")
    p.add_argument("--pick", help="tên trong voices/ hoặc vs:<id> của kho giọng ngoài")
    p.add_argument("--consent", help="bắt buộc nếu giọng của kho giọng ngoài chưa ghi căn cứ đồng ý")
    a = ap.parse_args()

    if a.cmd == "devices":
        for d in audio_devices():
            print(d)
        return

    meta = None
    if a.cmd == "import":
        if not os.path.exists(a.file):
            sys.exit(f"Không thấy file: {a.file}")
        meta = save(a.file, a.name, f"import:{os.path.basename(a.file)}", check_consent(a.consent), a.text,
                    a.start, a.end)
    elif a.cmd == "record":
        consent = check_consent(a.consent)
        devs = audio_devices()
        dev = a.device or next((d for d in devs if not re.search(r"steam|virtual|mixer", d, re.I)), None)
        if not dev:
            sys.exit("Không thấy mic; chạy lệnh devices để xem.")
        print(f"Mic: {dev}\nĐọc to, tự nhiên như đang quay video ({a.seconds}s), ví dụ:\n\n  {READ_ALOUD}\n")
        input("Nhấn Enter để bắt đầu thu...")
        with tempfile.TemporaryDirectory() as tmp:
            raw = os.path.join(tmp, "mic.wav")
            ffmpeg("-f", "dshow", "-i", f"audio={dev}", "-t", str(a.seconds), raw)
            meta = save(raw, a.name, f"record:{dev}", consent, a.text)
    elif a.cmd == "preset":
        lib = []
        for j in sorted(glob.glob(os.path.join(LIB, "*.json"))):
            with open(j, encoding="utf-8") as f:
                lib.append(json.load(f))
        vs = vs_profiles()
        if a.list or not a.pick:
            print("Thư viện dự án (voices/):")
            for m in lib:
                print(f"  {m['name']:<22} {m['duration_s']:>5}s  {m['consent']:<26} {m['ref_text'][:50]}")
            print("Kho giọng ngoài:")
            for m in vs:
                print(f"  {m['id']:<22} {m['name'][:20]:<20} {m['consent'] or '(chưa ghi đồng ý)':<26}"
                      f"{' demo' if m['demo'] else ''}")
            return
        hit = next((m for m in lib if m["name"] == a.pick), None)
        if hit:
            meta = hit
            if a.text:
                meta = {**hit, "ref_text": a.text}
        else:
            v = next((m for m in vs if m["id"] == a.pick), None)
            if not v:
                sys.exit(f"Không có giọng {a.pick}; xem preset --list.")
            consent = v["consent"] or check_consent(a.consent)
            name = re.sub(r"[^a-z0-9]+", "-", f"vs-{v['name']}".lower()).strip("-") or "vs-voice"
            meta = save(v["wav"], name, f"voicestudio:{v['id']}", consent, a.text or v["ref_text"] or None)

    if a.apply:
        if not a.char:
            sys.exit("--apply cần --char")
        apply(meta, a.char)


if __name__ == "__main__":
    main()
