"""Căn mốc thời gian từng từ cho phụ đề karaoke (faster-whisper + ánh xạ về đúng chữ kịch bản)."""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

_WIN_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def split_display_words(text: str) -> list[str]:
    return [w for w in re.split(r"\s+", (text or "").strip()) if w]


def _norm_tok(w: str) -> str:
    s = unicodedata.normalize("NFKC", w).lower()
    return re.sub(r"[^\w]", "", s, flags=re.UNICODE)


def proportional_words(text: str, start: float, end: float) -> list[dict]:
    """Dự phòng thuần Python: chia [start, end] tỉ lệ theo độ dài từ + dấu câu."""
    words = split_display_words(text)
    if not words:
        return []
    end = max(end, start + 0.05)
    weights = []
    for w in words:
        base = max(1.0, float(len(_norm_tok(w)) or len(w)))
        if w.endswith((",", ";")):
            base += 1.5
        elif w.endswith((".", "!", "?")):
            base += 2.5
        weights.append(base)
    tot = sum(weights) or 1.0
    span = end - start
    out = []
    cur = start
    for w, wt in zip(words, weights):
        dt = span * (wt / tot)
        nxt = min(end, cur + dt)
        out.append({"word": w, "start": round(cur, 3), "end": round(max(nxt, cur + 0.03), 3)})
        cur = nxt
    out[-1]["end"] = round(end, 3)
    return out


def map_asr_to_script(script_text: str, asr_words: list[dict], win_start: float, win_end: float) -> list[dict]:
    """Ánh xạ timestamp Whisper lên ĐÚNG từng từ kịch bản gốc để không bao giờ sai chính tả."""
    words = split_display_words(script_text)
    if not words:
        return []
    if not asr_words or win_end <= win_start:
        return proportional_words(script_text, win_start, win_end)

    sw_norm = [_norm_tok(w) for w in words]
    aw_norm = [_norm_tok(a.get("word", "")) for a in asr_words]
    sm = difflib.SequenceMatcher(None, sw_norm, aw_norm)
    matched: list[tuple[float, float] | None] = [None] * len(words)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                a = asr_words[j1 + k]
                s0 = max(win_start, float(a["start"]))
                s1 = min(win_end, max(s0 + 0.03, float(a["end"])))
                matched[i1 + k] = (s0, s1)

    # Nếu quá ít khớp (< 30%), fallback tỉ lệ từ toàn khoảng nói phát hiện được
    hits = [m for m in matched if m is not None]
    if len(hits) < max(1, int(len(words) * 0.25)):
        a0 = max(win_start, float(asr_words[0]["start"]))
        a1 = min(win_end, max(a0 + 0.1, float(asr_words[-1]["end"])))
        return proportional_words(script_text, a0, a1)

    # Nội suy mượt mọi đoạn chưa khớp nằm giữa các neo
    idx = 0
    while idx < len(words):
        if matched[idx] is not None:
            idx += 1
            continue
        end_idx = idx
        while end_idx < len(words) and matched[end_idx] is None:
            end_idx += 1
        left_t = matched[idx - 1][1] if idx > 0 else max(win_start, float(asr_words[0]["start"]) - 0.05)
        right_t = matched[end_idx][0] if end_idx < len(words) else min(win_end, float(asr_words[-1]["end"]) + 0.05)
        if right_t <= left_t:
            right_t = min(win_end, left_t + 0.08 * (end_idx - idx))
        seg_text = " ".join(words[idx:end_idx])
        fill = proportional_words(seg_text, left_t, max(right_t, left_t + 0.05))
        for k, fitem in enumerate(fill):
            matched[idx + k] = (fitem["start"], fitem["end"])
        idx = end_idx

    out = []
    prev_end = win_start
    for w, span in zip(words, matched):
        s0 = max(prev_end, min(win_end - 0.03, span[0]))
        s1 = max(s0 + 0.03, min(win_end, span[1]))
        out.append({"word": w, "start": round(s0, 3), "end": round(s1, 3)})
        prev_end = s1
    return out


def align_timeline_words(jobs: list[dict], *, whisper_py: str | None = None,
                         cache_dir: str | None = None) -> dict[str, list[dict]]:
    """jobs: [{id, wav, text, clip_start, clip_dur, ain, voice_at}]. Trả {id: [word dicts ở trục timeline]}."""
    if not jobs:
        return {}
    cache_file = Path(cache_dir) / "word_align_cache.json" if cache_dir else None
    cache: dict = {}
    if cache_file and cache_file.is_file():
        try:
            cache = json.loads(cache_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cache = {}

    need_whisper = []
    raw_asr: dict[str, list[dict]] = {}
    for j in jobs:
        sid = j["id"]
        wav = j.get("wav")
        text = (j.get("text") or "").strip()
        if not text:
            raw_asr[sid] = []
            continue
        if not wav or not os.path.isfile(wav):
            raw_asr[sid] = []
            continue
        st = os.stat(wav)
        key = hashlib.sha1(f"{wav}|{st.st_size}|{st.st_mtime_ns}|{text}".encode("utf-8")).hexdigest()
        j["_cache_key"] = key
        if key in cache:
            raw_asr[sid] = cache[key]
        else:
            need_whisper.append({"id": sid, "wav": wav, "key": key})

    use_whisper = (
        need_whisper
        and whisper_py
        and os.path.isfile(whisper_py)
        and os.environ.get("UGC_EXTERNAL_DATA") != "0"
    )
    if use_whisper:
        with tempfile.TemporaryDirectory() as td:
            in_json = os.path.join(td, "in.json")
            out_json = os.path.join(td, "out.json")
            Path(in_json).write_text(json.dumps(need_whisper, ensure_ascii=False), encoding="utf-8")
            r = subprocess.run(
                [whisper_py, "-I", __file__, "--batch", in_json, "--out", out_json],
                capture_output=True, text=True, timeout=180, creationflags=_WIN_HIDDEN,
            )
            if r.returncode == 0 and os.path.isfile(out_json):
                try:
                    got = json.loads(Path(out_json).read_text(encoding="utf-8"))
                    for item in need_whisper:
                        words = got.get(item["id"], [])
                        raw_asr[item["id"]] = words
                        cache[item["key"]] = words
                except (OSError, ValueError):
                    pass

    if cache_file and need_whisper and cache:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(cache, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    out: dict[str, list[dict]] = {}
    for j in jobs:
        sid = j["id"]
        text = (j.get("text") or "").strip()
        if not text:
            out[sid] = []
            continue
        cs = float(j.get("clip_start", 0.0))
        cd = max(0.1, float(j.get("clip_dur", 1.0)))
        ce = cs + cd
        ain = float(j.get("ain", 0.0))
        vat = float(j.get("voice_at", 0.0))
        shift = cs + vat - ain
        asr = raw_asr.get(sid) or []
        shifted_asr = []
        for w in asr:
            ws = float(w["start"]) + shift
            we = float(w["end"]) + shift
            if we > cs and ws < ce:
                shifted_asr.append({"word": w["word"], "start": max(cs, ws), "end": min(ce, max(ws + 0.03, we))})
        out[sid] = map_asr_to_script(text, shifted_asr, cs + vat, ce)
    return out


def _cli_batch(batch_json: str, out_json: str) -> None:
    from faster_whisper import WhisperModel  # noqa: E402
    jobs = json.loads(Path(batch_json).read_text(encoding="utf-8"))
    wm = WhisperModel("small", device="cpu", compute_type="int8")
    res: dict[str, list[dict]] = {}
    for j in jobs:
        segs, _ = wm.transcribe(j["wav"], language="vi", beam_size=5, word_timestamps=True)
        words = []
        for seg in segs:
            for w in getattr(seg, "words", None) or []:
                t = (w.word or "").strip()
                if t:
                    words.append({"word": t, "start": round(float(w.start), 3), "end": round(float(w.end), 3)})
        res[j["id"]] = words
    Path(out_json).write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--batch", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    _cli_batch(a.batch, a.out)

