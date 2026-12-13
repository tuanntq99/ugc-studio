"""Đo chỉ số giọng: tốc độ, ngắt nghỉ, cao độ (biên độ ngữ điệu), độ động, tiếng phòng."""
import sys
import numpy as np
import soundfile as sf
import torch
import torchaudio.functional as AF


def load(p):
    x, sr = sf.read(p, always_2d=True)
    x = x.mean(1).astype(np.float32)
    if sr != 16000:
        x = AF.resample(torch.from_numpy(x), sr, 16000).numpy()
    return x, 16000


def metrics(p, words):
    x, sr = load(p)
    hop = 160
    fr = np.lib.stride_tricks.sliding_window_view(x, 400)[::hop]
    rms = np.sqrt((fr ** 2).mean(1) + 1e-12)
    db = 20 * np.log10(rms + 1e-9)
    floor = np.percentile(db, 5)
    peak = np.percentile(db, 95)
    voiced = db > max(floor + 15, peak - 30)
    # đoạn nghỉ >= 150 ms bên trong lời nói
    idx = np.where(voiced)[0]
    speech_start, speech_end = idx[0] * hop / sr, idx[-1] * hop / sr
    pauses, run = [], 0
    for v in voiced[idx[0]:idx[-1]]:
        if not v:
            run += 1
        else:
            if run * hop / sr >= 0.15:
                pauses.append(round(run * hop / sr, 2))
            run = 0
    f0 = AF.detect_pitch_frequency(torch.from_numpy(x)[None], sr, frame_time=0.02, freq_low=70, freq_high=500)[0].numpy()
    f0v = f0[(f0 > 75) & (f0 < 480)]
    st = 12 * np.log2(f0v / np.median(f0v))
    dur = speech_end - speech_start
    return {
        "speech_s": round(dur, 2),
        "lead_in_s": round(speech_start, 2),
        "tail_s": round(len(x) / sr - speech_end, 2),
        "words_per_s": round(words / dur, 2),
        "pauses_s": pauses,
        "f0_median_hz": round(float(np.median(f0v)), 0),
        "pitch_range_semitones_p10_p90": round(float(np.percentile(st, 90) - np.percentile(st, 10)), 1),
        "pitch_std_semitones": round(float(np.std(st)), 2),
        "loudness_dynamic_db_p95_p50": round(float(peak - np.percentile(db[voiced], 50)), 1),
        "room_noise_floor_db": round(float(floor), 1),
    }


if __name__ == "__main__":
    for p in sys.argv[1:]:
        name, n = p.rsplit("::", 1)
        print(name.replace("\\", "/").split("/")[-1], metrics(name, int(n)))
