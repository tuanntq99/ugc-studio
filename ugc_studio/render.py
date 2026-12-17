"""Render ⑤ / keyframe ④: đọc tiến độ, ước tính thời gian, so cảnh đổi, dọn phần dở.

Không import pipeline. Mọi đường dẫn tính từ paths.DATA_ROOT lúc gọi (test monkeypatch được).
"""
import hashlib
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from statistics import median

from . import comfy, doctor, install_cfg, paths, script, store, validate
from .jobs import JobRunner

log = logging.getLogger("ugc_studio.render")
MODES = ("all", "changed", "full")   # all/changed: làm tiếp + làm lại cảnh đổi · full: làm lại mọi cảnh

STAGES = {"validate", "voice", "render", "assemble", "done", "error", "keyframes"}
_INT_KEYS = ("v", "pid", "step", "total")
_STR_KEYS = ("started", "updated", "shot", "type", "message", "error")
VOICE_MIN = 5.5          # phút tạo giọng (cả bộ)
ASSEMBLE_MIN = 0.5       # phút dựng video
SHOT_MIN = {"talk": 2.6, "action": 1.7, "library": 1.7, "insert": 0.0, "broll": 0.0}
_ORDER = {"talk": 0, "action": 1, "library": 1, "insert": 2, "broll": 2}   # giống run_video.py

DEFAULT_RENDER_OPTS = {
    "resolution": "1080p",
    "shot_mode": "one_shot",
    "hero_keyframe": "",
    "action_preset": "",
    "subtitle_style": "karaoke",
    "safe_zone": "tiktok_shop",
    "bgm": "",
    "bgm_vol": 0.18,
    "sku_pip": False,
    "fast_draft": False,
    "interp": "auto",
    "encoder": "auto",
}


def normalize_render_opts(raw: dict | None) -> dict:
    d = dict(DEFAULT_RENDER_OPTS)
    if not isinstance(raw, dict):
        return d
    if raw.get("resolution") in ("720p", "1080p"):
        d["resolution"] = raw["resolution"]
    if raw.get("shot_mode") in ("one_shot", "multi_cut"):
        d["shot_mode"] = raw["shot_mode"]
    if isinstance(raw.get("hero_keyframe"), str):
        hk = raw["hero_keyframe"].strip()
        if "/" not in hk and "\\" not in hk and ".." not in hk and re.fullmatch(r"[A-Za-z0-9_-]{0,60}", hk):
            d["hero_keyframe"] = hk
    if isinstance(raw.get("action_preset"), str):
        ap = raw["action_preset"].strip()
        if "/" not in ap and "\\" not in ap and ".." not in ap and re.fullmatch(r"[a-z0-9_-]{0,60}", ap):
            d["action_preset"] = ap
    if raw.get("subtitle_style") in ("karaoke", "static", "off"):
        d["subtitle_style"] = raw["subtitle_style"]
    if raw.get("safe_zone") in ("tiktok_shop", "tiktok_std", "reels"):
        d["safe_zone"] = raw["safe_zone"]
    if isinstance(raw.get("bgm"), str):
        clean_b = raw["bgm"].strip()
        if "/" not in clean_b and "\\" not in clean_b and ".." not in clean_b:
            d["bgm"] = clean_b
    try:
        bv = float(raw.get("bgm_vol", d["bgm_vol"]))
        if math.isfinite(bv):
            d["bgm_vol"] = max(0.0, min(0.5, round(bv, 2)))
    except (TypeError, ValueError):
        pass
    d["sku_pip"] = bool(raw.get("sku_pip", d["sku_pip"]))
    d["fast_draft"] = bool(raw.get("fast_draft", d["fast_draft"]))
    if raw.get("interp") in ("auto", "rife", "ffmpeg_fast", "minterpolate"):
        d["interp"] = raw["interp"]
    if raw.get("encoder") in ("auto", "nvenc", "libx264"):
        d["encoder"] = raw["encoder"]
    return d


def render_opts_of(shots: dict | None) -> dict:
    raw = shots.get("render_opts") if isinstance(shots, dict) else None
    return normalize_render_opts(raw) if isinstance(raw, dict) else dict(DEFAULT_RENDER_OPTS)


def render_opts_changed(shots: dict, used: dict | None) -> bool:
    """Cài đặt hậu kỳ khác lần ráp trước -> chỉ ráp lại, KHÔNG render lại cảnh GPU."""
    if not isinstance(used, dict):
        return False
    cur = normalize_render_opts(shots.get("render_opts")) if isinstance(shots.get("render_opts"), dict) else None
    old = normalize_render_opts(used.get("render_opts")) if isinstance(used.get("render_opts"), dict) else None
    return cur != old


def read_progress(path) -> dict | None:
    """Ảnh chụp tiến độ đã làm sạch; None nếu thiếu, đang ghi dở, hỏng hoặc stage lạ."""
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict) or d.get("stage") not in STAGES:
        return None
    out = {"stage": d["stage"]}
    for k in _INT_KEYS:
        v = d.get(k)
        out[k] = v if isinstance(v, int) and not isinstance(v, bool) else None
    for k in _STR_KEYS:
        v = d.get(k)
        out[k] = v if isinstance(v, str) else None
    e = d.get("elapsed")
    ok = isinstance(e, (int, float)) and not isinstance(e, bool) and math.isfinite(e) and e >= 0
    out["elapsed"] = float(e) if ok else None
    return out


def pipeline_order(shots: dict) -> list[dict]:
    """Thứ tự run_video.py render: talk → action/library → insert (giữ thứ tự gốc trong cùng nhóm)."""
    return sorted(shots.get("shots", []), key=lambda s: _ORDER.get(s.get("type"), 1))


def baseline_minutes(shots: dict) -> float:
    """5,5 phút giọng + 2,6·talk + 1,7·(action|library) + 0,5 phút dựng (spec §7)."""
    return VOICE_MIN + sum(SHOT_MIN.get(s.get("type"), 0.0) for s in shots.get("shots", [])) + ASSEMBLE_MIN


def stats_path() -> Path:
    return paths.LOGS / "render_stats.json"


def load_stats(path=None) -> dict | None:
    """Đọc logs/render_stats.json; None nếu thiếu/hỏng."""
    try:
        d = json.loads(Path(path or stats_path()).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def k_factor(stats: dict | None) -> float:
    """Trung vị ratio (thực tế/ước tính) của tối đa 5 lần gần nhất; 1.0 nếu chưa có."""
    if not isinstance(stats, dict):
        return 1.0
    runs = stats.get("runs")
    if not isinstance(runs, list):
        return 1.0
    ratios = [r["ratio"] for r in runs[-5:]
              if isinstance(r, dict) and isinstance(r.get("ratio"), (int, float))
              and not isinstance(r.get("ratio"), bool) and math.isfinite(r["ratio"]) and r["ratio"] > 0]
    return float(median(ratios)) if ratios else 1.0


def record_run(stats_path_: Path, entry: dict) -> None:
    """Nối một lần chạy vào {"runs": [...]}, chỉ giữ 5 phần tử cuối, ghi atomic."""
    d = load_stats(stats_path_)
    runs = d.get("runs") if d else None
    runs = runs if isinstance(runs, list) else []
    store.atomic_write_json(Path(stats_path_), {"runs": (runs + [entry])[-5:]})


_SID = re.compile(r"[A-Za-z0-9_-]{1,40}")


def _canon(shot: dict) -> str:
    return json.dumps(shot, sort_keys=True, ensure_ascii=False)


def pace_changed(shots: dict, used: dict | None) -> bool:
    """Nhịp ghép khác lần ráp trước (work/shots_used.json). Thiếu/sai = "vua" cả hai phía; chưa có ảnh chụp → False.

    Tách khỏi changed_shots: đổi nhịp không làm cảnh nào phải render lại, chỉ ráp lại."""
    if not isinstance(used, dict):
        return False
    return script.pace_of(shots) != script.pace_of(used)


def changed_shots(shots: dict, used: dict | None, keyframes: dict | None = None) -> list[str]:
    """Id cảnh thêm mới hoặc khác nội dung so với lần render trước (work/shots_used.json).

    Chưa có ảnh chụp (used=None) → không biết gì → trả []. Cảnh đã bị xóa không trả.
    keyframes (keyframe_stamps hiện tại): cảnh có file keyframe khác lúc render cũng tính là đổi,
    chỉ khi ảnh chụp có `_keyframes`.
    """
    if not isinstance(used, dict) or not isinstance(used.get("shots"), list):
        return []
    cur = shots.get("shots") if isinstance(shots, dict) else None
    old = {s.get("id"): _canon(s) for s in used["shots"] if isinstance(s, dict)}
    old_kf = used.get("_keyframes") if isinstance(keyframes, dict) else None

    def kf_changed(s):
        pose = _kf_pose(s)
        return isinstance(old_kf, dict) and pose is not None and old_kf.get(pose) != keyframes.get(pose)
    return [s.get("id") for s in (cur if isinstance(cur, list) else [])
            if isinstance(s, dict) and (old.get(s.get("id")) != _canon(s) or kf_changed(s))]


def _kf_pose(shot) -> str | None:
    pose = shot.get("keyframe") if isinstance(shot, dict) else None
    return pose if isinstance(pose, str) and pose and shot.get("type") not in ("insert", "broll") else None


_HASH_CACHE: dict[str, tuple[int, int, str]] = {}


def _file_hash(f: Path) -> str | None:
    try:
        st = f.stat()
        hit = _HASH_CACHE.get(str(f))
        if hit and hit[:2] == (st.st_size, st.st_mtime_ns):
            return hit[2]
        h = hashlib.sha1(f.read_bytes()).hexdigest()
    except OSError:
        return None
    _HASH_CACHE[str(f)] = (st.st_size, st.st_mtime_ns, h)
    return h


def keyframe_stamps(shots: dict, *, data_root=None, meta: dict | None = None) -> dict:
    """sha1 file keyframe của mỗi tư thế mà shots dùng (bỏ tư thế chưa có file)."""
    if not isinstance(shots, dict) or not isinstance(shots.get("shots"), list):
        return {}
    root = Path(data_root) if data_root is not None else paths.DATA_ROOT
    kdir = root / "chars" / str(shots.get("char")) / "keyframes" / str(shots.get("location"))
    pdir = kdir / str(shots.get("product"))
    meta = _pose_meta() if meta is None else meta
    out = {}
    for s in shots["shots"]:
        pose = _kf_pose(s)
        if pose and pose not in out:
            h = _file_hash(_dest(pose, meta, kdir, pdir))
            if h:
                out[pose] = h
    return out


def video_dir(vid: str) -> Path:
    return paths.DATA_ROOT / "videos" / vid


def snapshot_shots(vid: str, shots: dict, keyframes: dict | None = None) -> Path:
    """Ghi bản shots đã đem render vào videos/<vid>/work/shots_used.json (file của app)."""
    p = video_dir(vid) / "work" / "shots_used.json"
    store.atomic_write_json(p, shots if keyframes is None else {**shots, "_keyframes": keyframes})
    return p


def read_used(vid: str) -> dict | None:
    try:
        d = json.loads((video_dir(vid) / "work" / "shots_used.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def backup_video(mp4: Path) -> Path | None:
    """Chép <stem>.mp4 → <stem>.bak.mp4 (đè bản cũ, chỉ giữ 1 bản). Không có mp4 → None."""
    mp4 = Path(mp4)
    if not mp4.is_file():
        return None
    dest = mp4.with_name(f"{mp4.stem}.bak{mp4.suffix}")
    shutil.copyfile(mp4, dest)
    return dest


def clear_shot_outputs(vid: str, sids: list[str]) -> list[str]:
    """Xóa đầu ra của đúng các cảnh sids (clip, wav, file tạm còn sót) và cache 1-shot nếu có cảnh bị xóa."""
    vdir = video_dir(vid)
    shots_dir, voice_dir = vdir / "work" / "shots", vdir / "work" / "voice"
    gone = []
    valid_sids = [sid for sid in sids if isinstance(sid, str) and _SID.fullmatch(sid)]
    extra_cands = ([shots_dir / "one_shot.mp4", shots_dir / "one_shot.meta.json", vdir / "work" / "one_shot_voice.wav"]
                   if valid_sids else [])
    for sid in valid_sids:
        cands = [shots_dir / f"{sid}.mp4", shots_dir / f"{sid}.wav", shots_dir / f"{sid}_vo.wav",
                 shots_dir / f"{sid}_os.wav", voice_dir / f"{sid}.wav"] + extra_cands
        extra_cands = []
        if shots_dir.is_dir():
            for p in shots_dir.iterdir():
                rest = p.name[len(sid):]
                if p.name.startswith(sid) and rest[:1] in (".", "_") and "tmp" in rest:
                    cands.append(p)
        for p in cands:
            if p.is_file():
                p.unlink()
                rel = p.relative_to(vdir).as_posix()
                if rel not in gone:
                    gone.append(rel)
    return gone


def estimate_remaining(shots: dict, progress: dict | None, k: float, actuals: dict | None = None) -> float:
    """Phút còn lại (≥ 0).

    - Chưa chạy / validate / voice: baseline × k.
    - render: tổng các cảnh chưa xong theo pipeline_order + phút dựng. Cảnh có loại trong
      `actuals` ({type: phút/cảnh đo thật}) dùng số thật, KHÔNG nhân k; còn lại SHOT_MIN × k.
      "Chưa xong" = từ vị trí step (1-based) trở đi; nếu message != "xong cảnh" thì tính cả cảnh ở step.
    - assemble: ASSEMBLE_MIN × k. done / error / keyframes: 0.
    """
    k = k if isinstance(k, (int, float)) and k > 0 else 1.0
    actuals = actuals or {}
    stage = progress.get("stage") if progress else None
    if stage in (None, "validate", "voice"):
        return baseline_minutes(shots) * k
    if stage == "assemble":
        return ASSEMBLE_MIN * k
    if stage != "render":
        return 0.0
    step = progress.get("step") or 1
    start = step if progress.get("message") == "xong cảnh" else step - 1
    total = 0.0
    for s in pipeline_order(shots)[max(start, 0):]:
        t = s.get("type")
        total += actuals[t] if t in actuals else SHOT_MIN.get(t, 0.0) * k
    return max(total + ASSEMBLE_MIN * k, 0.0)


# ---------- preflight ⑤ ----------

_which = shutil.which   # biến module để doctor/test thay được
ESTIMATE_NOTE = "ước tính theo số đo cũ, có thể lệch"
_PY_TIMEOUT = 20


def pipeline_python() -> str:
    return install_cfg.get("pipeline_py") or "python"


def pipeline_env() -> dict:
    """Môi trường cho script pipeline: env -> install.json -> mặc định cũ (pipeline/cfg.py đọc lại các biến này)."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    r = install_cfg.resolved()
    env["COMFY_DIR"] = str(paths.COMFY_DIR)
    env["UGC_COMFY_URL"] = os.environ.get("UGC_COMFY_URL") or "http://127.0.0.1:8188"
    env["UGC_DATA_ROOT"] = str(paths.DATA_ROOT)
    env["UGC_MODELS_DIR"] = r["models_dir"]
    env["UGC_PYTHON"] = r["pipeline_py"]
    env["UGC_VOX_PY"], env["UGC_WHISPER_PY"] = voice_paths()
    env["UGC_OCR_PY"] = r["ocr_py"]
    if install_cfg.get("hf_app_cache"):     # chỉ khi app đã tải model HF vào đó; không thì giữ cache của người dùng
        env["HF_HUB_CACHE"] = os.path.join(r["models_dir"], "hf")
    ff = install_cfg.get("ffmpeg")
    if ff:
        d = ff if os.path.isdir(ff) else os.path.dirname(ff)
        if d:
            env["PATH"] = d + os.pathsep + env.get("PATH", "")
    return env


def voice_paths() -> tuple[str, str]:
    """(vox_py, whisper_py): env -> install.json -> mặc định cũ (whisper_py thiếu thì dùng vox_py)."""
    r = install_cfg.resolved()
    return (r["vox_py"], r["whisper_py"])


def _check_shots(shots: dict) -> list[dict]:
    return validate.check_shots(shots)


def _keyframe_missing(vid: str, shots: dict) -> list[str]:
    """Tên tư thế (keyframe) mà các cảnh cần nhưng chưa có file ảnh."""
    if str(paths.SCRIPTS) not in sys.path:
        sys.path.insert(0, str(paths.SCRIPTS))
    from assets import keyframe_path
    miss = []
    for s in shots.get("shots", []):
        pose = s.get("keyframe")
        if not pose or pose in miss:
            continue
        try:
            rel = keyframe_path(shots.get("char"), shots.get("location"), shots.get("product"), pose)
        except KeyError:
            miss.append(pose)
            continue
        if not (paths.DATA_ROOT / rel).is_file():
            miss.append(pose)
    return miss


def _py_imports(run, py: str, module: str) -> bool:
    try:
        p = run([py, "-c", f"import {module}"], capture_output=True, text=True, timeout=_PY_TIMEOUT,
                env=pipeline_env(), creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return p.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _mk(id_, ok, label, fix):
    return {"id": id_, "ok": bool(ok), "level": "ok" if ok else "bad", "label": label, "fix": None if ok else fix}


def preflight(vid: str, *, which=None, exists=None, disk=None, run=None, data_root=None) -> dict:
    """Danh sách kiểm trước khi render ⑤; ok = mọi mục đạt."""
    which = which or _which
    exists = exists or (lambda p: Path(p).exists())
    disk = disk or shutil.disk_usage
    run = run or subprocess.run
    root = Path(data_root) if data_root is not None else paths.DATA_ROOT
    vdir = root / "videos" / vid
    checks = []

    shots = None
    try:
        shots = json.loads((vdir / "shots.json").read_text(encoding="utf-8"))
        if not isinstance(shots, dict):
            shots = None
    except (OSError, ValueError):
        shots = None
    if shots is None:
        checks.append(_mk("shots", False, "Chưa đọc được kịch bản cảnh", "Mở ③ để tạo hoặc lưu lại kịch bản."))
        shots = {"shots": []}
    else:
        bad = [i for i in _check_shots(shots) if i.get("level") in ("error", "keyframe")]
        checks.append(_mk("shots", not bad, "Kịch bản cảnh hợp lệ" if not bad else f"Kịch bản có {len(bad)} lỗi",
                          bad[0].get("msg") if bad else None))
        missing = _keyframe_missing(vid, shots)
        checks.append(_mk("keyframes", not missing, "Đủ khung đầu cho các cảnh" if not missing
                          else "Thiếu khung đầu: " + ", ".join(missing), "Mở ④ để tạo khung"))

    py = pipeline_python()
    checks.append(_mk("python", _py_imports(run, py, "PIL"), "Python của pipeline có Pillow",
                      "Đặt biến UGC_PYTHON trỏ python có Pillow."))
    for tool in ("ffmpeg", "ffprobe", "curl"):
        checks.append(_mk(tool, which(tool) is not None, f"Có {tool}", "Cài ffmpeg và thêm vào PATH."))
    vox, whisper = voice_paths()
    checks.append(_mk("voice", exists(vox) and exists(whisper), "Có OmniVoice và Whisper",
                      "Cài OmniVoice / Whisper theo RUNBOOK."))
    checks.append(_mk("comfy", exists(paths.COMFY_DIR) and exists(paths.COMFY_PY), "Có ComfyUI",
                      "Cài ComfyUI hoặc đặt biến COMFY_DIR."))
    checks.append(_mk("cv2", _py_imports(run, py, "cv2"), "Python của pipeline có cv2",
                      "Cài opencv-python vào python của pipeline."))
    try:
        free_ok = disk(root).free >= doctor.MIN_FREE_GB * 1024**3
    except OSError:
        free_ok = False
    checks.append(_mk("disk", free_ok, "Ổ đĩa đủ chỗ", f"Dọn ổ đĩa, nên còn trên {doctor.MIN_FREE_GB} GB."))

    try:
        used = json.loads((vdir / "work" / "shots_used.json").read_text(encoding="utf-8"))
        used = used if isinstance(used, dict) else None
    except (OSError, ValueError):
        used = None
    stats = load_stats()
    changed = changed_shots(shots, used, keyframe_stamps(shots, data_root=root))
    return {"checks": checks, "ok": all(c["ok"] for c in checks), "changed": changed,
            "pace": script.pace_of(shots), "pace_changed": pace_changed(shots, used),
            "mp4_exists": (vdir / f"{vid}.mp4").is_file(),
            "estimate_min": round(baseline_minutes(shots) * k_factor(stats), 1),
            "estimate_note": "" if stats else ESTIMATE_NOTE}


# ---------- RenderRunner ----------

class BusyError(Exception):
    """Đang có một việc render/keyframe khác chạy."""


def _kill_tree(pid: int) -> None:
    try:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)], capture_output=True, timeout=10,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.TimeoutExpired):
        pass


def _tail(path: Path, n: int = 2000) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")[-n:]
    except OSError:
        return None


def _fresh(snap: dict | None, t0: datetime) -> dict | None:
    """Bỏ ảnh chụp cũ của lần chạy trước (started trước khi job bắt đầu); thiếu `started` thì giữ."""
    if not snap or not snap.get("started"):
        return snap
    try:
        return snap if datetime.fromisoformat(snap["started"]) >= t0.replace(microsecond=0) else None
    except ValueError:
        return snap


class RenderRunner:
    """Chạy run_video.py / gen_keyframes.py như tiến trình con, theo dõi qua file tiến độ. Một việc một lúc."""

    def __init__(self, popen=None, killer=None, watcher=None):
        self._popen = popen or subprocess.Popen
        self._watcher = watcher or (lambda: None)   # bật comfy_idle_watch.py trước mỗi lần chạy
        self._killer = killer or _kill_tree
        self._jobs = JobRunner()
        self._lock = threading.Lock()
        self._active: dict | None = None
        self._last: dict[str, dict] = {}
        self._last_jid: str | None = None
        self._last_vid: str | None = None

    # -- đường dẫn
    @staticmethod
    def _work(vid: str) -> Path:
        return video_dir(vid) / "work"

    def _progress_path(self, vid: str, kind: str) -> Path:
        return self._work(vid) / ("progress.json" if kind == "render" else "progress_kf.json")

    # -- vào/ra
    def _begin(self, vid: str, kind: str) -> dict:
        with self._lock:   # kiểm cờ bận TRƯỚC mọi việc khác
            if self._active is not None:
                raise BusyError("Đang chạy một việc khác, đợi xong hoặc hủy trước.")
            self._active = {"vid": vid, "kind": kind, "cancel": threading.Event(), "t0": datetime.now()}
            return self._active

    def _release(self) -> None:
        with self._lock:
            self._active = None

    def _spawn(self, vid: str, argv: list[str]):
        try:
            self._watcher()
        except Exception as e:   # không có watcher vẫn render được
            log.warning("không bật được watcher ComfyUI: %s", e)
        work = self._work(vid)
        work.mkdir(parents=True, exist_ok=True)
        flags = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)
        with open(work / "log_app.txt", "ab") as lf:
            return self._popen(argv, cwd=str(paths.SCRIPTS), stdout=lf, stderr=subprocess.STDOUT,
                               creationflags=flags, env=pipeline_env(), shell=False)

    def _read_shots(self, vid: str) -> dict:
        return json.loads((video_dir(vid) / "shots.json").read_text(encoding="utf-8"))

    def start_render(self, vid: str, mode: str = "all") -> str:
        act = self._begin(vid, "render")
        try:
            if mode not in MODES:
                raise ValueError(f"mode không hợp lệ: {mode}")
            shots = self._read_shots(vid)
            vdir = video_dir(vid)
            kf = keyframe_stamps(shots)
            # Cảnh đã đổi luôn phải làm lại (kể cả "Render tiếp"), nếu không ảnh chụp mới sẽ che mất chỗ sửa.
            if mode == "full":
                clear_shot_outputs(vid, [s.get("id") for s in shots.get("shots", [])])
            else:
                clear_shot_outputs(vid, changed_shots(shots, read_used(vid), kf))
            reused = any((vdir / "work" / "shots" / f"{s.get('id')}.mp4").is_file() for s in shots.get("shots", []))
            backup_video(vdir / f"{vid}.mp4")
            snapshot_shots(vid, shots, kf)
            prog = self._progress_path(vid, "render")
            proc = self._spawn(vid, [pipeline_python(), str(paths.SCRIPTS / "run_video.py"),
                                     str(vdir / "shots.json"), "--progress", str(prog)])
            # ETA chỉ học từ lần chạy trọn vẹn: không có clip nào dùng lại
            estimate = baseline_minutes(shots) if not reused else None
            return self._launch(vid, act, proc, prog, estimate)
        except BaseException:
            self._release()
            raise

    def start_keyframes(self, vid: str, pose: str, seeds: str = "1,2") -> str:
        act = self._begin(vid, "keyframes")
        act["pose"] = pose
        try:
            shots = self._read_shots(vid)
            prog = self._progress_path(vid, "keyframes")
            proc = self._spawn(vid, [pipeline_python(), str(paths.SCRIPTS / "gen_keyframes.py"),
                                     "--char", str(shots.get("char")), "--loc", str(shots.get("location")),
                                     "--product", str(shots.get("product")), "--poses", pose, "--seeds", seeds,
                                     "--progress", str(prog)])
            return self._launch(vid, act, proc, prog, None)
        except BaseException:
            self._release()
            raise

    def _launch(self, vid, act, proc, prog, estimate) -> str:
        act["ready"] = threading.Event()   # chờ gán act["jid"] xong rồi luồng theo dõi mới chạy

        def fn(_cancel, _progress):
            act["ready"].wait(2)
            return self._watch(vid, act, proc, prog, estimate)
        jid = self._jobs.start(act["kind"], fn)
        act["jid"], self._last_jid, self._last_vid = jid, jid, vid
        act["ready"].set()
        return jid

    # -- luồng theo dõi
    def _watch(self, vid, act, proc, prog, estimate) -> dict:
        try:
            result = self._loop(vid, act, proc, prog, estimate)
        except Exception as e:   # không để cờ bận kẹt
            result = {"state": "error", "message": f"Lỗi theo dõi tiến trình: {type(e).__name__}", "log_tail": None}
        result["job"] = act.get("jid")
        with self._lock:
            self._last[vid] = {**result, "kind": act["kind"], "pose": act.get("pose")}
            self._active = None
        return result

    def _loop(self, vid, act, proc, prog, estimate) -> dict:
        cancel = act["cancel"]
        while True:
            if cancel.is_set():
                self._killer(proc.pid)   # proc.pid là tiến trình ta tự sinh; không tin pid trong file (có thể cũ)
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    log.warning("tiến trình %s chưa dừng sau 15 s", proc.pid)
                snap = _fresh(read_progress(prog), act["t0"])
                try:
                    if act["kind"] == "render" and snap:
                        if snap.get("message") == "đang render" and snap.get("shot"):
                            clear_shot_outputs(vid, [snap["shot"]])
                        elif snap.get("stage") == "assemble":   # mp4 dở; bản tốt đã ở .bak.mp4 từ lúc bắt đầu
                            (video_dir(vid) / f"{vid}.mp4").unlink(missing_ok=True)
                except OSError:
                    log.warning("không dọn được phần dở của %s sau khi hủy", vid, exc_info=True)
                if proc.poll() is None:
                    return {"state": "cancelled", "log_tail": None,
                            "message": "Đã gửi lệnh hủy nhưng tiến trình chưa dừng hẳn — kiểm Task Manager."}
                return {"state": "cancelled", "message": "Đã hủy", "log_tail": None}
            rc = proc.poll()
            if rc is not None:
                snap = read_progress(prog)
                if rc == 0:
                    self._record(snap, estimate, act)
                    return {"state": "done", "message": "Xong", "log_tail": None}
                msg = (snap or {}).get("error") or "Tiến trình dừng giữa chừng"
                return {"state": "error", "message": msg, "log_tail": _tail(self._work(vid) / "log_app.txt")}
            cancel.wait(0.5)

    @staticmethod
    def _record(snap, estimate, act) -> None:
        if not estimate:
            return
        elapsed = (snap or {}).get("elapsed")
        actual = (elapsed if elapsed else (datetime.now() - act["t0"]).total_seconds()) / 60
        if actual <= 0:
            return
        try:
            record_run(stats_path(), {"date": datetime.now().isoformat(timespec="seconds"),
                                      "estimate_min": round(estimate, 2), "actual_min": round(actual, 2),
                                      "ratio": round(actual / estimate, 3)})
        except OSError:
            pass

    # -- hỏi trạng thái / hủy
    def status(self, vid: str, kind: str | None = None) -> dict:
        """kind = "render" | "keyframes" để chỉ nhìn một loại việc; None = việc gần nhất của vid."""
        with self._lock:
            act = self._active if self._active and self._active["vid"] == vid else None
            last = self._last.get(vid)
        if act and kind not in (None, act["kind"]):
            act = None
        if last and kind not in (None, last["kind"]):
            last = None
        if act:
            snap = _fresh(read_progress(self._progress_path(vid, act["kind"])), act["t0"])
            return {"state": "running", "job": act.get("jid"), "progress": snap, "log_tail": None, "message": "",
                    "pose": act.get("pose")}
        if last:
            return {"state": last["state"], "job": last.get("job"), "pose": last.get("pose"),
                    "progress": read_progress(self._progress_path(vid, last["kind"])),
                    "log_tail": last.get("log_tail"), "message": last.get("message", "")}
        snap = read_progress(self._progress_path(vid, kind or "render"))
        out = {"state": "idle", "job": None, "progress": snap, "log_tail": None, "message": ""}
        if kind in (None, "render") and snap and snap["stage"] not in ("done", "error"):
            out["interrupted"] = True
        return out

    def cancel(self, vid: str) -> bool:
        with self._lock:
            act = self._active
            if act is None or act["vid"] != vid:
                return False
            act["cancel"].set()
            return True

    def active(self) -> bool:
        with self._lock:
            return self._active is not None

    def run_if_idle(self, vid: str, fn):
        """Chạy fn dưới khóa của runner, chỉ khi vid không đang render/keyframe (BusyError nếu đang)."""
        with self._lock:
            if self._active is not None and self._active["vid"] == vid:
                raise BusyError("Video này đang chạy.")
            return fn()

    def active_vid(self) -> str | None:
        with self._lock:
            return self._active["vid"] if self._active else None

    def cancel_all(self) -> None:
        with self._lock:
            if self._active:
                self._active["cancel"].set()

    # -- chỉ cho test
    def wait_for_test(self, timeout: float = 5) -> dict:
        deadline = time.monotonic() + timeout
        while self._last_jid and time.monotonic() < deadline:
            if self._jobs.status(self._last_jid)["state"] != "running":
                break
            time.sleep(0.02)
        return self.status(self._last_vid) if self._last_vid else {"state": "idle"}

    def _stop_for_test(self) -> None:
        self.cancel_all()
        self.wait_for_test()


def _default_watcher() -> None:
    comfy.ensure_watcher(*comfy.minutes())


RUNNER = RenderRunner(watcher=_default_watcher)


# ---------- keyframe ④ ----------

_CAND_RE = re.compile(r"^(?P<pose>.+)_s(?P<seed>\d+)\.png$")


def _pose_meta() -> dict:
    """actions/poses.json qua scripts/assets.py; thiếu scripts → {} (mọi tư thế coi là cần sản phẩm)."""
    try:
        if str(paths.SCRIPTS) not in sys.path:
            sys.path.insert(0, str(paths.SCRIPTS))
        from assets import poses
        return poses()
    except Exception:
        return {}


def _kf_ctx(vid: str, data_root):
    root = Path(data_root) if data_root is not None else paths.DATA_ROOT
    shots = json.loads((root / "videos" / vid / "shots.json").read_text(encoding="utf-8"))
    kdir = root / "chars" / str(shots.get("char")) / "keyframes" / str(shots.get("location"))
    return root, shots, kdir, kdir / str(shots.get("product"))   # (gốc, shots, thư mục chung, thư mục theo sản phẩm)


def _rel(path: Path, root: Path) -> str:
    return Path(path).relative_to(root).as_posix()


def _dest(pose: str, meta: dict, kdir: Path, pdir: Path) -> Path:
    needs = meta.get(pose, {}).get("product", True)
    return (pdir if needs else kdir) / f"{pose}.png"


def _cand_files(cand: Path, pose: str) -> dict[int, Path]:
    out = {}
    if cand.is_dir():
        for f in cand.iterdir():
            m = _CAND_RE.match(f.name)
            if m and m["pose"] == pose and f.is_file():
                out[int(m["seed"])] = f
    return out


def keyframe_poses(vid: str, *, data_root=None, pose_meta=None) -> dict:
    root, shots, kdir, pdir = _kf_ctx(vid, data_root)
    meta = pose_meta if pose_meta is not None else _pose_meta()
    order, by_pose = [], {}
    for sh in shots.get("shots", []):
        pose = sh.get("keyframe")
        if sh.get("type") == "insert" or not pose:
            continue
        if pose not in by_pose:
            order.append(pose)
            by_pose[pose] = []
        by_pose[pose].append(sh.get("id"))
    out = []
    for pose in order:
        dest = _dest(pose, meta, kdir, pdir)
        cands = _cand_files(pdir / "_cand", pose)
        status = "done" if dest.is_file() else "cand" if cands else "none"
        thumb = dest if status == "done" else cands[max(cands)] if cands else None
        out.append({"pose": pose, "status": status, "shots": by_pose[pose],
                    "needs_product": meta.get(pose, {}).get("product", True),
                    "path": _rel(dest, root) if status == "done" else None, "candidates": len(cands),
                    "thumb_url": thumb.as_uri() if thumb else None,
                    "thumb": _rel(thumb, root) if thumb else None})
    missing = sum(1 for p in out if p["status"] != "done")
    return {"vid": vid, "ready": missing == 0, "missing": missing, "poses": out}


def _label_of(cand: Path, stem: str) -> str | None:
    try:
        st = json.loads((cand / f"{stem}_work" / "report.json").read_text(encoding="utf-8")).get("status")
    except (OSError, ValueError):
        return None
    return "ok" if st == "pass" else "warn" if st else None


def merge_scores(cand_dir) -> None:
    """Gộp identity.json (mặt) và <ứng viên>_work/report.json (nhãn) vào _cand/_scores.json."""
    cand = Path(cand_dir)
    try:
        rows = json.loads((cand / "identity.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    # identity.json chỉ chấm ảnh của lần chạy mới: giữ điểm cũ của ứng viên còn trên đĩa
    try:
        old = json.loads((cand / "_scores.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        old = {}
    scores = {k: v for k, v in old.items() if (cand / k).is_file()} if isinstance(old, dict) else {}
    for r in rows if isinstance(rows, list) else []:
        name = Path(str(r.get("image", ""))).name
        if name:
            scores[name] = {"face": r.get("cosine"), "pass": r.get("pass"), "label": _label_of(cand, Path(name).stem)}
    store.atomic_write_json(cand / "_scores.json", scores)


def snapshot_review(vid: str, pose: str, *, data_root=None) -> Path | None:
    """Chép _cand/_review.jpg → _review_<pose>.jpg để bảng của lần sau không đè bảng của tư thế này."""
    _, _, _, pdir = _kf_ctx(vid, data_root)
    src = pdir / "_cand" / "_review.jpg"
    if not src.is_file():
        return None
    dest = src.with_name(f"_review_{pose}.jpg")
    shutil.copyfile(src, dest)
    return dest


def keyframe_candidates(vid: str, pose: str, *, data_root=None) -> dict:
    root, _, _, pdir = _kf_ctx(vid, data_root)
    cand = pdir / "_cand"
    try:
        scores = json.loads((cand / "_scores.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        scores = {}
    out = []
    for seed, f in sorted(_cand_files(cand, pose).items()):
        sc = scores.get(f.name) if isinstance(scores, dict) else None
        sc = sc if isinstance(sc, dict) else {}
        face = sc.get("face")
        out.append({"seed": seed, "file": f.name, "url": f.as_uri(), "rel": _rel(f, root),
                    "face": float(face) if isinstance(face, (int, float)) and not isinstance(face, bool) else None,
                    "face_ok": sc.get("pass") if isinstance(sc.get("pass"), bool) else None,
                    "label": _label_of(cand, f.stem)})
    review = next((p for p in (cand / f"_review_{pose}.jpg", cand / "_review.jpg") if p.is_file()), None)
    return {"pose": pose, "review_url": review.as_uri() if review else None,
            "review": _rel(review, root) if review else None, "candidates": out}


PICK_TIMEOUT = 300


def _run_pick(vid: str, pose: str, seed: int) -> None:
    """gen_keyframes.py --pick <pose>=s<seed>; lỗi → RuntimeError kèm 2000 ký tự cuối stderr."""
    shots = json.loads((video_dir(vid) / "shots.json").read_text(encoding="utf-8"))
    try:
        p = subprocess.run([pipeline_python(), str(paths.SCRIPTS / "gen_keyframes.py"), "--char", str(shots.get("char")),
                            "--loc", str(shots.get("location")), "--product", str(shots.get("product")),
                            "--pick", f"{pose}=s{seed}"],
                           cwd=str(paths.SCRIPTS), env=pipeline_env(), shell=False, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=PICK_TIMEOUT,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"gen_keyframes --pick quá {PICK_TIMEOUT} s, đã dừng")
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "")[-2000:] or "gen_keyframes --pick lỗi")


def keyframe_pick(vid: str, pose: str, seed: int, *, overwrite: bool = False, data_root=None) -> dict:
    root, _, kdir, pdir = _kf_ctx(vid, data_root)
    dest = _dest(pose, _pose_meta(), kdir, pdir)
    if not (pdir / "_cand" / f"{pose}_s{seed}.png").is_file():
        raise FileNotFoundError(f"Chưa có ứng viên {pose} seed {seed}")
    if dest.exists() and not overwrite:
        raise store.ExistsError(str(dest))
    bak = store.backup(dest) if dest.exists() else None
    try:
        _run_pick(vid, pose, seed)
    except BaseException:   # script chép dở → trả khung cũ (hoặc bỏ file dở nếu trước đó chưa có)
        try:
            if bak:
                shutil.copyfile(bak, dest)
            else:
                dest.unlink(missing_ok=True)
        except OSError:
            log.warning("không khôi phục được %s", dest, exc_info=True)
        raise
    return {"path": _rel(dest, root), "backup": _rel(bak, root) if bak else None}


def build_fast_draft(vid: str, *, data_root=None) -> Path:
    """Tạo nhanh video nháp (720p, 0 giây GPU ComfyUI) để duyệt nhịp, giọng, phụ đề & Safe-Zone trong app."""
    root = Path(data_root) if data_root is not None else paths.DATA_ROOT
    vdir = root / "videos" / vid
    shots_d = json.loads((vdir / "shots.json").read_text(encoding="utf-8"))
    char_d = json.loads((root / "chars" / shots_d["char"] / "char.json").read_text(encoding="utf-8"))
    prod_d = json.loads((root / "products" / shots_d["product"] / "product.json").read_text(encoding="utf-8"))

    if str(paths.SCRIPTS) not in sys.path:
        sys.path.insert(0, str(paths.SCRIPTS))
    import assemble
    import bgm
    import broll_render
    import pace
    import word_align
    from assets import keyframe_path
    from video_enc import video_codec_args

    work = vdir / "work"
    draft_work = work / "draft"
    draft_shots = draft_work / "shots"
    draft_shots.mkdir(parents=True, exist_ok=True)
    opts = {**render_opts_of(shots_d), "resolution": "720p"}
    W, H = 720, 1280
    pk = pace.pace_of(shots_d)
    win_hidden = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    # Silent roomtone fallback nếu file roomtone gốc không có trong test
    rt_rel = (char_d.get("voice") or {}).get("roomtone") or ""
    roomtone = root / rt_rel if rt_rel else draft_work / "silent_room.wav"
    if not roomtone.is_file():
        roomtone = draft_work / "silent_room.wav"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=mono", "-t", "2", str(roomtone)],
            check=True, creationflags=win_hidden,
        )

    skus = prod_d.get("skus") or {}
    first_sku_rel = (next(iter(skus.values()), {}) or {}).get("ref")
    first_sku = root / first_sku_rel if first_sku_rel else None

    one_shot_hero = None
    if opts.get("shot_mode") == "one_shot":
        cands = ([opts["hero_keyframe"]] if opts.get("hero_keyframe") else []) + [
            s.get("keyframe") for s in shots_d.get("shots", []) if s.get("keyframe") and "closeup" not in str(s.get("keyframe"))
        ] + [s.get("keyframe") for s in shots_d.get("shots", []) if s.get("keyframe")] + ["vanity_hold_bottle"]
        for kf_name in cands:
            try:
                cand = root / keyframe_path(shots_d["char"], shots_d["location"], shots_d["product"], kf_name)
                if cand.is_file():
                    one_shot_hero = cand
                    break
            except KeyError:
                pass

    tl_shots = []
    t = 0.0
    for s in shots_d.get("shots", []):
        sid = s["id"]
        typ = s.get("type", "talk")
        dur = max(0.8, float(s.get("dur") or 3.0))
        existing_clip = work / "shots" / f"{sid}.mp4"
        draft_clip = draft_shots / f"{sid}.mp4"

        if opts.get("shot_mode") == "one_shot" and one_shot_hero is not None:
            vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,"
                  f"crop={W}:{H},fps=24,setsar=1,format=yuv420p")
            subprocess.run(
                ["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(one_shot_hero), "-t", f"{dur:.3f}",
                 "-vf", vf, *video_codec_args(opts["encoder"], crf=22), str(draft_clip)],
                check=True, creationflags=win_hidden,
            )
            clip_use = draft_clip
        elif existing_clip.is_file():
            clip_use = existing_clip
        elif typ == "broll":
            br_key = s.get("broll")
            br_rel = ((prod_d.get("broll") or {}).get(br_key) or {}).get("video") if br_key else None
            if br_rel and (root / br_rel).is_file():
                broll_render.render_broll_clip(str(root / br_rel), dur, [W, H], str(draft_clip), encoder=opts["encoder"])
                clip_use = draft_clip
            else:
                sku_k = s.get("sku") or next(iter(skus), None)
                sref = (skus.get(sku_k) or {}).get("ref") if sku_k else None
                if sref and (root / sref).is_file():
                    broll_render.render_sku_showcase(str(root / sref), dur, [W, H], str(draft_clip),
                                                     move=s.get("move", "zoom_in"), encoder=opts["encoder"])
                    clip_use = draft_clip
                else:
                    subprocess.run(
                        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=#2B1B2E:s={W}x{H}:r=24:d={dur:.3f}",
                         *video_codec_args(opts["encoder"], crf=22), str(draft_clip)],
                        check=True, creationflags=win_hidden,
                    )
                    clip_use = draft_clip
        else:
            kf_name = s.get("keyframe")
            img_p = None
            if kf_name:
                try:
                    cand = root / keyframe_path(shots_d["char"], shots_d["location"], shots_d["product"], kf_name)
                    if cand.is_file():
                        img_p = cand
                except KeyError:
                    pass
            if img_p is None and first_sku and first_sku.is_file():
                img_p = first_sku
            if img_p is not None:
                vf = (f"scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,"
                      f"crop={W}:{H},fps=24,setsar=1,format=yuv420p")
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(img_p), "-t", f"{dur:.3f}",
                     "-vf", vf, *video_codec_args(opts["encoder"], crf=22), str(draft_clip)],
                    check=True, creationflags=win_hidden,
                )
            else:
                subprocess.run(
                    ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=c=#2B1B2E:s={W}x{H}:r=24:d={dur:.3f}",
                     *video_codec_args(opts["encoder"], crf=22), str(draft_clip)],
                    check=True, creationflags=win_hidden,
                )
            clip_use = draft_clip

        voice_cand = next((p for p in (work / "shots" / f"{sid}.wav", work / "shots" / f"{sid}_vo.wav", work / "voice" / f"{sid}.wav")
                           if p.is_file()), None)
        caption = s.get("line") or s.get("vo")
        entry = {
            "id": sid, "type": typ, "video": str(clip_use),
            "start": round(t, 3), "dur": round(dur, 3),
            "voice": str(voice_cand) if voice_cand else None, "voice_at": 0.0,
            "vin": 0.0, "ain": 0.0, "caption": caption,
        }
        if caption and opts.get("subtitle_style", "karaoke") == "karaoke":
            if voice_cand:
                entry["words"] = word_align.align_timeline_words(
                    [{"id": sid, "wav": str(voice_cand), "text": caption, "clip_start": entry["start"], "clip_dur": entry["dur"]}],
                    whisper_py=voice_paths()[1], cache_dir=str(work),
                ).get(sid, [])
            else:
                entry["words"] = word_align.proportional_words(caption, entry["start"], entry["start"] + entry["dur"])
        tl_shots.append(entry)
        t += dur

    tl_extra = {"render_opts": opts}
    if opts.get("bgm"):
        bp = bgm.resolve_bgm(opts["bgm"], root)
        if bp:
            tl_extra["bgm_path"] = str(bp)
    if opts.get("sku_pip") and first_sku and first_sku.is_file():
        pip_out = str(draft_work / "overlay" / "sku_pip.png")
        broll_render.build_pip_card(str(first_sku), pip_out, canvas_w=W)
        tl_extra["sku_pip_png"] = pip_out

    (draft_work / "timeline.json").write_text(
        json.dumps({"size": [W, H], "overlays": [], "shots": tl_shots, **tl_extra}, ensure_ascii=False, indent=1),
        encoding="utf-8",
    )
    out = work / "draft_preview.mp4"
    assemble.assemble(str(draft_work), str(roomtone), str(out))
    return out
