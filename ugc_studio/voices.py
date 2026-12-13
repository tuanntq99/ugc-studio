"""Thư viện giọng (real-character/voices/) và giọng của nhân vật (chars/<id>/char.json → voice).

Chỉ 3 hàm được ghi char.json: save_style (pick/speed), revert (quay lại giọng trước) và Khóa (voice_ref.py
preset --apply, chạy ở api). Mẫu không có căn cứ đồng ý hoặc do OmniVoice/VoiceStudio design đọc ra bị chặn.
"""
import datetime
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

from . import paths, render

log = logging.getLogger(__name__)

NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")
CHAR_RE = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
PICKS = ("lively", "short", "emotion")
# Bản sao khóa/nhãn của scripts/moods.py (CI không có scripts/); test_mood_keys_match_pipeline giữ hai bên trùng.
MOOD_KEYS = ("hoi", "haohung", "nhonhe", "chot")
MOOD_LABELS = {"hoi": "Hỏi", "haohung": "Hào hứng", "nhonhe": "Nhỏ nhẹ", "chot": "Chốt"}
SPEED_MIN, SPEED_MAX, SPEED_STEP = 1.0, 1.3, 0.05
BLOCKED_PREFIXES = ("synthetic:voicestudiodesign", "synthetic:omnivoice")   # so sánh sau khi bỏ khoảng trắng, -, _ …
TRIAL_HINT_S = 170   # đo ở Task 1: ~164 s (nạp VoxCPM2 + 2 seed + Whisper kiểm chữ)
SAMPLE_LINE = "Mình dùng được gần một tháng rồi, thấy da đẹp lên thấy rõ luôn á."


def _root(root) -> Path:
    return Path(root) if root is not None else paths.DATA_ROOT


def blocked(consent, kind=None) -> bool:
    if kind == "design":
        return True
    c = re.sub(r"[^a-z0-9:]", "", (consent or "").lower())   # "synthetic: Omni-Voice" cũng bị chặn
    return not c or c.startswith(BLOCKED_PREFIXES)


def _read_json(p: Path):
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _entry(m: dict, root: Path) -> dict | None:
    if not isinstance(m, dict) or not NAME_RE.match(str(m.get("name") or "")):
        return None
    if blocked(m.get("consent")) or not (root / str(m.get("wav") or "")).is_file():
        return None
    return {"name": m["name"], "wav": m["wav"], "ref_text": m.get("ref_text") or "",
            "duration_s": m.get("duration_s"), "source": m.get("source") or "", "consent": m["consent"],
            "warnings": list(m.get("warnings") or [])}


def library(root=None) -> list[dict]:
    root = _root(root)
    out = []
    for f in sorted((root / "voices").glob("*.json")):
        e = _entry(_read_json(f), root)
        if e and e["name"] == f.stem:
            out.append(e)
    return out


def get_voice(name, root=None) -> dict:
    root = _root(root)
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise ValueError("Tên giọng không hợp lệ")
    e = _entry(_read_json(root / "voices" / f"{name}.json"), root)
    if not e or e["name"] != name:
        raise ValueError("Không có giọng này trong thư viện, hoặc giọng chưa có căn cứ đồng ý")
    return e


def char_path(cid, root=None) -> Path:
    if not isinstance(cid, str) or not CHAR_RE.match(cid):
        raise ValueError("Mã nhân vật không hợp lệ")
    p = _root(root) / "chars" / cid / "char.json"
    if not p.is_file():
        raise ValueError("Không có nhân vật này")
    return p


def _load_char(cid, root) -> tuple[Path, dict]:
    p = char_path(cid, root)
    d = _read_json(p)
    if not isinstance(d, dict):
        raise ValueError("char.json của nhân vật bị hỏng")
    if not isinstance(d.get("voice"), dict):
        d["voice"] = {}
    return p, d


def _write_char(p: Path, d: dict) -> None:
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)


def _lib_consent(ref_wav: str, ref_text: str, root: Path) -> str | None:
    name = _match({"ref_wav": ref_wav, "ref_text": ref_text}, root)
    return next((e["consent"] for e in library(root) if e["name"] == name), None) if name else None


def _match(v: dict, root: Path) -> str | None:
    ref = str(v.get("ref_wav") or "")
    base = ref.replace("\\", "/").rsplit("/", 1)[-1]
    for e in library(root):
        if e["wav"] == ref:
            return e["name"]
    for e in library(root):
        if e["source"] == f"import:{base}" and e["ref_text"] == (v.get("ref_text") or ""):
            return e["name"]
    return None


def moods_ok(voice: dict, root) -> bool:
    """Câu mẫu hợp lệ: đủ 4 khóa, mọi file wav có thật dưới root, và for_ref == voice.ref_wav (cùng luật scripts/moods.py)."""
    m = voice.get("moods")
    if not isinstance(m, dict) or m.get("for_ref") != voice.get("ref_wav"):
        return False
    items = m.get("items")
    if not isinstance(items, dict):
        return False
    for k in MOOD_KEYS:
        it = items.get(k)
        if not isinstance(it, dict) or not it.get("wav") or not it.get("text"):
            return False
        if not os.path.isfile(os.path.join(str(root), it["wav"])):
            return False
    return True


def char_voice(cid, root=None) -> dict:
    root = _root(root)
    _, d = _load_char(cid, root)
    v = d["voice"]
    speed = v.get("speed", 1.0)
    ok = moods_ok(v, root)
    return {"ref_wav": v.get("ref_wav") or "", "ref_text": v.get("ref_text") or "",
            "consent": v.get("ref_consent") or "", "name": _match(v, root),
            "pick": v.get("pick") if v.get("pick") in PICKS else "lively",
            "speed": speed if isinstance(speed, (int, float)) and not isinstance(speed, bool) else 1.0,
            "history": len(v.get("history") or []),
            "moods_ok": ok,
            "moods": {k: {"label": MOOD_LABELS[k], "text": v["moods"]["items"][k]["text"]} for k in MOOD_KEYS}
                     if ok else {}}


def check_speed(speed) -> float:
    if isinstance(speed, bool) or not isinstance(speed, (int, float)):
        raise ValueError("Tốc độ phải là số")
    s = round(float(speed), 2)
    steps = (s - SPEED_MIN) / SPEED_STEP
    if not SPEED_MIN - 1e-9 <= s <= SPEED_MAX + 1e-9 or abs(steps - round(steps)) > 1e-6:
        raise ValueError("Tốc độ phải từ 1,00 đến 1,30, bước 0,05")
    return s


def _stage_moods(moods_dir, cid) -> dict:
    """Kiểm moods_dir (trong mood_trial_root, đủ picked/<key>.wav và <key>/text.txt) → {key: (wav_nguồn, lời)}."""
    base = mood_trial_root()
    try:
        md = Path(moods_dir).resolve()
        md.relative_to(base.resolve())
    except (ValueError, OSError, TypeError):
        raise ValueError("Thư mục câu mẫu không hợp lệ")
    out = {}
    for k in MOOD_KEYS:
        try:
            wav = _inside(md / "picked" / f"{k}.wav", md)
            text = (_inside(md / k / "text.txt", md).read_text(encoding="utf-8")).strip()
        except (ValueError, OSError):
            raise ValueError("Câu mẫu chưa đủ 4 cảm xúc")
        if not text:
            raise ValueError("Câu mẫu chưa đủ 4 cảm xúc")
        out[k] = (wav, text)
    return out


def _drop_old_moods(base: Path, keep: str) -> None:
    """Xóa câu mẫu cũ sau khi char.json đã trỏ sang bản mới (tốt nhất có thể, chỉ đụng thư mục moods/ của nhân vật)."""
    try:
        for f in base.iterdir():
            if f.is_dir() and f.name != keep and re.fullmatch(r"[0-9a-f]{8}", f.name):
                shutil.rmtree(f, ignore_errors=True)
            elif f.is_file() and re.fullmatch(r"(?:%s)\.wav(?:\.tmp)?" % "|".join(MOOD_KEYS), f.name):
                f.unlink(missing_ok=True)
    except OSError:
        log.warning("không dọn được câu mẫu cũ ở %s", base)


def save_style(cid, pick, speed, moods_dir=None, root=None) -> dict:
    root = _root(root)
    if pick not in PICKS:
        raise ValueError("Kiểu giọng không hợp lệ")
    s = check_speed(speed)
    p, d = _load_char(cid, root)
    v = d["voice"]
    if pick == "emotion":
        if moods_dir is not None:
            staged = _stage_moods(moods_dir, cid)
            if not v.get("ref_wav"):
                raise ValueError("Nhân vật chưa có giọng")
            base = root / "chars" / cid / "voice" / "moods"
            token = uuid.uuid4().hex[:8]
            dst = base / token
            items = {}
            try:
                dst.mkdir(parents=True)
                for k, (wav, text) in staged.items():
                    shutil.copyfile(wav, dst / f"{k}.wav")
                    items[k] = {"wav": f"chars/{cid}/voice/moods/{token}/{k}.wav", "text": text}
                v["moods"] = {"for_ref": v.get("ref_wav") or "", "items": items}
                v["pick"], v["speed"] = pick, s
                _write_char(p, d)
            except BaseException:
                shutil.rmtree(dst, ignore_errors=True)
                raise
            _drop_old_moods(base, token)
            return char_voice(cid, root)
        elif not moods_ok(v, root):
            raise ValueError("Chưa có câu mẫu cảm xúc hợp lệ cho giọng này")
    v["pick"], v["speed"] = pick, s
    _write_char(p, d)
    return char_voice(cid, root)


def revert(cid, root=None) -> dict:
    root = _root(root)
    p, d = _load_char(cid, root)
    v = d["voice"]
    hist = v.get("history") or []
    if not hist or not isinstance(hist[-1], dict) or not hist[-1].get("ref_wav"):
        raise LookupError("Chưa có giọng trước để quay lại")
    prev = hist.pop()
    cur = {"ref_wav": v.get("ref_wav") or "", "ref_text": v.get("ref_text") or "",
           "until": datetime.date.today().isoformat()}
    if v.get("ref_consent"):
        cur["ref_consent"] = v["ref_consent"]
    v["ref_wav"], v["ref_text"] = prev["ref_wav"], prev.get("ref_text") or ""
    # voice_ref.apply() không ghi ref_consent vào history: lấy lại từ mục thư viện trùng giọng
    consent = prev.get("ref_consent") or _lib_consent(prev["ref_wav"], v["ref_text"], root)
    if consent:
        v["ref_consent"] = consent
    else:
        v.pop("ref_consent", None)
    if cur["ref_wav"]:
        hist.append(cur)
    v["history"] = hist
    _write_char(p, d)
    return char_voice(cid, root)


def set_ref_text(name, text, root=None) -> dict:
    root = _root(root)
    get_voice(name, root)
    t = text.strip() if isinstance(text, str) else ""
    if not t:
        raise ValueError("Lời câu mẫu không được để trống")
    f = root / "voices" / f"{name}.json"
    m = _read_json(f)
    m["ref_text"], m["text_from"] = t, "user"
    f.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    return get_voice(name, root)


def default_line(cid, root=None) -> str:
    root = _root(root)
    files = sorted((root / "videos").glob("*/shots.json"), key=lambda f: f.stat().st_mtime, reverse=True)
    for f in files:
        d = _read_json(f)
        if not isinstance(d, dict) or d.get("char") != cid:
            continue
        for s in d.get("shots") or []:
            t = isinstance(s, dict) and (s.get("line") or s.get("vo"))
            if isinstance(t, str) and t.strip():
                return t.strip()
    return SAMPLE_LINE


# ---- lệnh script (chạy trong paths.SCRIPTS) ----
class Cancelled(Exception):
    """Người dùng hủy việc đang chạy."""


def consent_ok(c) -> str:
    c = c.strip() if isinstance(c, str) else ""
    if c == "self":
        return c
    m = re.fullmatch(r"(file|synthetic|licensed):(.+)", c)
    if not m or not m.group(2).strip():
        raise ValueError("Chọn căn cứ đồng ý: giọng của tôi, có bản đồng ý, giọng AI tạo, hoặc giọng mua có giấy phép")
    if m.group(1) == "file" and not Path(m.group(2)).is_file():
        raise ValueError("Không thấy file bản đồng ý")
    if blocked(c):
        raise ValueError("Không dùng mẫu do OmniVoice hay VoiceStudio design tạo ra")
    return c


def _wh() -> list[str]:
    return [render.voice_paths()[1], "-I"]


def cmd_import(file, name, consent, start=None, end=None) -> list[str]:
    a = _wh() + ["voice_ref.py", "import", "--file", str(file), "--name", name, "--consent", consent]
    if start is not None:
        a += ["--start", str(start)]
    if end is not None:
        a += ["--end", str(end)]
    return a


def cmd_record(name, consent, device=None, seconds=15) -> list[str]:
    a = _wh() + ["voice_ref.py", "record", "--name", name, "--consent", consent, "--seconds", str(seconds)]
    return a + (["--device", device] if device else [])


def cmd_devices() -> list[str]:
    return _wh() + ["voice_ref.py", "devices"]


def cmd_lock(name, cid) -> list[str]:
    return _wh() + ["voice_ref.py", "preset", "--pick", name, "--char", cid, "--apply"]


def cmd_gen(ref_wav, ref_text, batch, out_dir) -> list[str]:
    return [render.voice_paths()[0], "-I", "gen_voice.py", "--ref-wav", str(ref_wav), "--ref-text", ref_text,
            "--batch", str(batch), "--out-dir", str(out_dir), "--seeds", "1", "2", "--no-clone"]


def cmd_pick(batch, out_dir, pick, speed) -> list[str]:
    return _wh() + ["pick_voice.py", "--batch", str(batch), "--dir", str(out_dir), "--style", pick,
                    "--speed", str(speed)]


def cmd_mood_refs(ref_wav, out_dir) -> list[str]:
    return [render.voice_paths()[0], "-I", "mood_refs.py", "--ref-wav", str(ref_wav), "--out", str(out_dir),
            "--seeds", "1", "2", "3", "4"]


def cmd_mood_pick(jobs, report, pick_dir) -> list[str]:
    return _wh() + ["prosody_pick.py", "--jobs", str(jobs), "--out", str(report), "--pick-dir", str(pick_dir)]


def cmd_tempo(src, dst, speed) -> list[str]:
    return ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-filter:a", f"atempo={speed}", str(dst)]


def _last_line(text: str) -> str:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip() and "it/s]" not in ln]
    return lines[-1][-300:] if lines else "Script thoát lỗi"


def run_script(argv, *, cwd=None, cancel=None, timeout=900, stdin_text=None, popen=subprocess.Popen) -> str:
    """Chạy script, trả stdout rồi stderr. Thoát lỗi → RuntimeError(dòng cuối); hủy/quá giờ → giết cả cây tiến trình."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        p = popen(argv, cwd=str(cwd or paths.SCRIPTS), stdin=subprocess.PIPE, stdout=out, stderr=err,
                  env=render.pipeline_env(), creationflags=flags, shell=False)
        try:
            p.stdin.write((stdin_text or "").encode("utf-8"))
            p.stdin.close()
        except OSError:
            pass
        t0 = time.monotonic()
        while p.poll() is None:
            if cancel is not None and cancel.is_set():
                render._kill_tree(p.pid)
                p.wait(10)
                raise Cancelled("Đã hủy")
            if time.monotonic() - t0 > timeout:
                render._kill_tree(p.pid)
                p.wait(10)
                raise RuntimeError("Quá thời gian chờ")
            time.sleep(0.1)
        out.seek(0)
        err.seek(0)
        text = out.read().decode("utf-8", errors="replace")
        etext = err.read().decode("utf-8", errors="replace")
    if p.returncode != 0:   # sys.exit("...") của script ghi ra stderr: ưu tiên dòng đó
        log.warning("script %s thoát %s\n%s", Path(str(argv[2] if len(argv) > 2 else argv[0])).name, p.returncode,
                    (text + etext)[-3000:])
        last = _last_line(etext if _last_line(etext) != "Script thoát lỗi" else text)
        if last.startswith(("Running on", "Loading", "Loaded", "voxcpm_model_path")):   # chết giữa chừng, không có lời báo
            last = f"Tiến trình dừng đột ngột (mã {p.returncode}) khi đang nạp model; có thể thiếu RAM/VRAM"
        raise RuntimeError(last)
    return text + etext


def trial_root() -> Path:
    return paths.APP_TMP / "voice-trial"


def mood_trial_root() -> Path:
    return paths.APP_TMP / "mood-trial"


def trial_take(d: Path) -> Path:
    """Bản gốc (trước atempo) mà pick_voice đã chọn: dùng để nghe ở tốc độ khác mà không đọc lại."""
    picks = _read_json(Path(d) / "picks.json")
    try:
        jid, info = next(iter(picks.items()))
        return _inside(Path(d) / jid / info["file"], Path(d))
    except (AttributeError, StopIteration, KeyError, TypeError):
        raise ValueError("Chưa có bản đọc thử")


def _inside(p: Path, base: Path) -> Path:
    try:
        r = p.resolve()
        r.relative_to(base.resolve())
    except (ValueError, OSError):
        raise ValueError("Đường dẫn âm thanh không hợp lệ")
    if not r.is_file():
        raise ValueError("Không tìm thấy file âm thanh")
    return r


def audio_path(kind, rel, cid=None, root=None) -> Path:
    root = _root(root)
    if kind == "voice":
        v = get_voice(rel, root)
        return _inside(root / v["wav"], root / "voices")
    if kind == "char":
        _, d = _load_char(cid, root)
        ref = str(d["voice"].get("ref_wav") or "")
        p = root / ref
        try:
            return _inside(p, root / "chars" / cid)
        except ValueError:
            return _inside(p, root / "voices")
    if kind == "trial" and isinstance(rel, str) and rel and not Path(rel).is_absolute():
        return _inside(trial_root() / rel, trial_root())
    if kind == "moodtrial" and isinstance(rel, str) and rel and not Path(rel).is_absolute():
        return _inside(mood_trial_root() / rel, mood_trial_root())
    if kind == "mood" and isinstance(rel, str) and rel and not Path(rel).is_absolute():
        char_path(cid, root)
        base = root / "chars" / cid / "voice" / "moods"
        _, d = _load_char(cid, root)
        items = (d["voice"].get("moods") or {}).get("items") or {}
        for k in MOOD_KEYS:
            if rel == f"{k}.wav" and isinstance(items.get(k), dict) and items[k].get("wav"):
                return _inside(root / items[k]["wav"], base)
    raise ValueError("Đường dẫn âm thanh không hợp lệ")
