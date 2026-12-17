"""Học công thức & hook trực tiếp từ Link (YouTube/TikTok) hoặc file MP4 trên máy."""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path
from urllib.parse import urlparse

from . import hooks, install_cfg, paths, pattern_ingest, patterns, store

VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv", ".m4v"}
MAX_VIDEO_BYTES = 500 * 1024 * 1024
MAX_DURATION_S = 600.0
_WIN_HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_YT_ID_RE = re.compile(r"(?:v=|/shorts/|youtu\.be/)([A-Za-z0-9_-]{11})")
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}

# Code nhỏ chạy trong Python của môi trường faster-whisper (truyền path wav/out qua argv)
_WHISPER_SNIPPET = (
    "import json, os, sys; "
    "wav, outp, offline = sys.argv[1], sys.argv[2], sys.argv[3] == '1'; "
    "from faster_whisper import WhisperModel; "
    "m = WhisperModel('small', device='cpu', compute_type='int8', local_files_only=offline); "
    "segs, _ = m.transcribe(wav, language='vi', beam_size=5, vad_filter=True); "
    "res = [{'start': round(float(s.start), 2), 'end': round(float(s.end), 2), 'text': (s.text or '').strip()} "
    "for s in segs if (s.text or '').strip()]; "
    "open(outp, 'w', encoding='utf-8').write(json.dumps(res, ensure_ascii=False))"
)


def _root(root=None) -> Path:
    return Path(root) if root is not None else paths.DATA_ROOT


def validate_video_url(url: str) -> str:
    """Kiểm tra URL công khai hợp lệ, chặn tham số CLI và địa chỉ cục bộ/nội bộ."""
    if not isinstance(url, str):
        raise ValueError("Link video phải là chuỗi văn bản")
    u = url.strip()
    if not u or len(u) > 1000:
        raise ValueError("Link video trống hoặc vượt quá 1000 ký tự")
    if u.startswith("-") or any(c.isspace() for c in u):
        raise ValueError("Link video không hợp lệ (không chứa khoảng trắng hay dấu '-' ở đầu)")
    pr = urlparse(u)
    if pr.scheme.lower() not in ("http", "https") or not pr.netloc:
        raise ValueError("Chỉ hỗ trợ link http:// hoặc https://")
    host = (pr.hostname or "").strip().lower()
    if not host or host in _LOCAL_HOSTS or host.endswith(".local"):
        raise ValueError("Không hỗ trợ tải từ địa chỉ mạng cục bộ/nội bộ")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise ValueError("Không hỗ trợ tải từ địa chỉ IP nội bộ")
    except ValueError as e:
        if "nội bộ" in str(e):
            raise
    return u


def validate_video_file(path: str | Path) -> Path:
    """Kiểm tra file video trên máy tồn tại, đúng định dạng và giới hạn dung lượng."""
    p = Path(path).resolve()
    if not p.is_file():
        raise ValueError("Không tìm thấy file video trên máy")
    if p.suffix.lower() not in VIDEO_EXTS:
        raise ValueError(f"Chỉ hỗ trợ file video {', '.join(sorted(VIDEO_EXTS))}")
    sz = p.stat().st_size
    if sz <= 0 or sz > MAX_VIDEO_BYTES:
        raise ValueError("Dung lượng file video không hợp lệ (tối đa 500 MB)")
    return p


def auto_slug(source: str, prefix: str = "vid") -> str:
    """Tạo slug hợp lệ (a-z0-9-_) từ link YouTube, URL hoặc tên file."""
    s = str(source or "").strip()
    m = _YT_ID_RE.search(s)
    if m:
        return f"yt-{m.group(1).lower()}"
    base = s
    if "://" in s:
        pr = urlparse(s)
        parts = [p for p in pr.path.split("/") if p]
        base = parts[-1] if parts else (pr.hostname or prefix)
    else:
        base = Path(s).stem or prefix
    norm = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode("ascii").lower()
    clean = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")[:40].strip("-")
    if not clean:
        h = hashlib.sha1(s.encode("utf-8", errors="ignore")).hexdigest()[:8]
        return f"{prefix}-{h}"
    if "://" in s:
        h = hashlib.sha1(s.encode("utf-8", errors="ignore")).hexdigest()[:6]
        slug = f"{clean[:36]}-{h}"
    else:
        slug = clean
    return slug[:60] if pattern_ingest.KEY_RE.match(slug[:60]) else f"{prefix}-clip"


def download_video_url(url: str, out_dir: Path) -> tuple[Path, dict]:
    """Tải video <= 720p về thư mục tạm bằng yt-dlp và đọc info.json nếu có."""
    clean_url = validate_video_url(url)
    ytdlp = shutil.which("yt-dlp")
    if not ytdlp:
        raise ValueError("Chưa cài yt-dlp trên máy — không thể tải trực tiếp từ Link (cài qua winget yt-dlp.yt-dlp)")
    out_dir.mkdir(parents=True, exist_ok=True)
    tmpl = str(out_dir / "src.%(ext)s")
    cmd = [
        ytdlp,
        "-f", "bv*[height<=720][ext=mp4]+ba[ext=m4a]/b[height<=720]/b",
        "--merge-output-format", "mp4",
        "--write-info-json",
        "--no-playlist",
        "--max-filesize", "250M",
        "--no-warnings",
        "-o", tmpl,
        "--", clean_url,
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=180, creationflags=_WIN_HIDDEN)
    mp4 = out_dir / "src.mp4"
    if r.returncode != 0 or not mp4.is_file():
        cands = [f for f in out_dir.iterdir() if f.suffix.lower() in VIDEO_EXTS and f.is_file()]
        if cands:
            mp4 = cands[0]
        else:
            err = (r.stderr or r.stdout or "Lỗi tải video").strip().splitlines()
            tail = err[-1] if err else "Không tải được video từ link"
            raise ValueError(f"Không tải được video từ link: {tail[:160]}")

    meta = {"url": clean_url, "title": "", "channel": "", "view_count": 0}
    info_path = next(out_dir.glob("*.info.json"), None)
    if info_path and info_path.is_file():
        try:
            d = json.loads(info_path.read_text(encoding="utf-8"))
            meta["title"] = str(d.get("title") or "")[:180]
            meta["channel"] = str(d.get("channel") or d.get("uploader") or "")[:100]
            meta["view_count"] = int(d.get("view_count") or 0)
            meta["url"] = str(d.get("webpage_url") or clean_url)
        except (OSError, ValueError, TypeError):
            pass
    return mp4, meta


def probe_video(mp4: Path) -> dict:
    """Đo kích thước, thời lượng và điểm cắt cảnh thực tế bằng ffprobe/ffmpeg."""
    if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
        raise ValueError("Thiếu ffmpeg/ffprobe trên máy để phân tích khung hình")
    rp = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "stream=codec_type,width,height:format=duration", "-of", "json", str(mp4)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=30, creationflags=_WIN_HIDDEN,
    )
    pj = json.loads(rp.stdout) if rp.returncode == 0 and rp.stdout.strip() else {}
    dur = float(pj.get("format", {}).get("duration") or 0.0)
    if dur <= 0.2:
        raise ValueError("File video hỏng hoặc thời lượng bằng 0")
    if dur > MAX_DURATION_S:
        raise ValueError(f"Video quá dài ({dur:.0f}s > {MAX_DURATION_S:.0f}s); chỉ phân tích clip ngắn tối đa 10 phút")
    w, h = 0, 0
    for st in pj.get("streams", []):
        if st.get("codec_type") == "video":
            w, h = int(st.get("width") or 0), int(st.get("height") or 0)
            break

    rc = subprocess.run(
        ["ffmpeg", "-i", str(mp4), "-vf", "select='gt(scene,0.32)',showinfo", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=90, creationflags=_WIN_HIDDEN,
    )
    cuts: list[float] = []
    for m in re.finditer(r"pts_time:([0-9]+(?:\.[0-9]+)?)", rc.stderr or ""):
        t = round(float(m.group(1)), 2)
        if not cuts or t - cuts[-1] >= 0.4:
            cuts.append(t)
    bounds = [0.0] + [c for c in cuts if 0.5 < c < max(1.0, dur - 0.5)] + [dur]
    shot_durs = [round(bounds[i + 1] - bounds[i], 2) for i in range(len(bounds) - 1)]
    asl = round(sum(shot_durs) / max(1, len(shot_durs)), 2)
    return {"duration_s": round(dur, 2), "width": w, "height": h, "cut_times": cuts, "asl_s": asl}


def _find_whisper_python() -> str | None:
    import importlib.util

    cands = [
        install_cfg.get("whisper_py"),
        os.environ.get("UGC_WHISPER_PY"),
        sys.executable,
    ]
    for c in cands:
        if not c:
            continue
        p = Path(str(c))
        if not p.is_file():
            continue
        if p.resolve() == Path(sys.executable).resolve():
            if importlib.util.find_spec("faster_whisper") is not None:
                return str(p)
            continue
        venv_sp = p.parents[1] / "Lib" / "site-packages" / "faster_whisper"
        if venv_sp.is_dir():
            return str(p)
    return None


def transcribe_video(mp4: Path, tmp_dir: Path) -> tuple[list[dict], str]:
    """Tách âm thanh 16kHz và phiên âm tiếng Việt qua faster-whisper nếu có."""
    if os.environ.get("UGC_EXTERNAL_DATA") == "0":
        return [], "Chế độ offline CI: bỏ qua Whisper, chỉ tách nhịp cảnh"
    wpy = _find_whisper_python()
    if not wpy:
        return [], "Chưa có faster-whisper — chỉ phân tích nhịp cắt cảnh"

    wav = tmp_dir / "audio.wav"
    try:
        rf = subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)],
            capture_output=True, text=True, timeout=60, creationflags=_WIN_HIDDEN,
        )
    except subprocess.TimeoutExpired:
        return [], "Quá thời gian tách âm thanh — chỉ tách nhịp cắt cảnh"
    if rf.returncode != 0 or not wav.is_file() or wav.stat().st_size < 1000:
        return [], "Video không có âm thanh rõ — chỉ tách nhịp cắt cảnh"

    out_json = tmp_dir / "transcript.json"
    for offline_flag in ("1", "0"):
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        if offline_flag == "1":
            env["HF_HUB_OFFLINE"] = "1"
        try:
            rw = subprocess.run(
                [wpy, "-I", "-c", _WHISPER_SNIPPET, str(wav), str(out_json), offline_flag],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                env=env, timeout=240, creationflags=_WIN_HIDDEN,
            )
        except subprocess.TimeoutExpired:
            continue
        if rw.returncode == 0 and out_json.is_file():
            try:
                segs = json.loads(out_json.read_text(encoding="utf-8"))
                if isinstance(segs, list):
                    return segs, (f"Đã phiên âm {len(segs)} câu tiếng Việt" if segs else "Không phát hiện lời thoại tiếng Việt")
            except (OSError, ValueError):
                pass
    return [], "Không nạp được model Whisper — chỉ tách nhịp cắt cảnh"


def _sanitize_line(text: str) -> str:
    s = re.sub(r"\s+", " ", str(text or "")).strip()
    if not s:
        return ""
    cleaned = pattern_ingest._clean_text(s)
    try:
        patterns._check_safe_text(cleaned, "text")
        return cleaned
    except ValueError:
        return "[lọc cụm chứng thực cá nhân; giữ nhịp cảnh]"


def _build_ref(slug: str, source_file: str, category: str, probe: dict, segs: list[dict], meta: dict) -> dict:
    dur = float(probe["duration_s"])
    cuts = [float(c) for c in (probe.get("cut_times") or []) if 0.4 < float(c) < dur - 0.4]
    if 2 <= len(cuts) <= 9:
        bounds = [0.0] + cuts + [dur]
    elif len(segs) >= 3:
        step = max(1, len(segs) // 6)
        bounds = [0.0]
        for i in range(step, len(segs), step):
            t = float(segs[i]["start"])
            if t - bounds[-1] >= 1.8 and dur - t >= 1.5:
                bounds.append(round(t, 2))
        bounds.append(dur)
    else:
        n = 5 if dur >= 20 else 4
        bounds = [round(dur * i / n, 2) for i in range(n + 1)]

    shots = []
    for idx in range(len(bounds) - 1):
        st, en = round(bounds[idx], 2), round(bounds[idx + 1], 2)
        sdur = round(max(0.5, en - st), 2)
        raw = " ".join(s["text"] for s in segs if float(s["end"]) > st and float(s["start"]) < en).strip()
        line = _sanitize_line(raw)
        words = len(re.findall(r"\S+", line))
        rate = round(words / max(0.5, sdur - 0.3), 2) if words else 0.0
        role = "hook" if idx == 0 else ("cta" if idx == len(bounds) - 2 else f"body_{idx + 1}")
        shots.append({
            "index": idx + 1, "start": st, "end": en, "dur": sdur,
            "role": role, "text": line or f"[cảnh {idx + 1} · {sdur}s]", "syllables_per_s": rate,
        })

    return {
        "slug": slug,
        "category": (category or "chung").strip() or "chung",
        "source_file": source_file,
        "source_channel": str(meta.get("channel") or ""),
        "source_title": str(meta.get("title") or ""),
        "view_count": int(meta.get("view_count") or 0),
        "duration_s": round(dur, 2),
        "shot_count": len(shots),
        "asl_s": float(probe.get("asl_s") or round(dur / max(1, len(shots)), 2)),
        "shots": shots,
    }


def _draft_hooks_from_segments(ref: dict, segs: list[dict]) -> list[dict]:
    src_label = ref.get("source_channel") or Path(str(ref.get("source_file") or "")).stem or ref["slug"]
    source_note = f"{src_label[:60]} (học từ video)".strip()[:120]
    cats = [ref.get("category") or "chung"]
    early = [s for s in segs if float(s.get("start", 99)) <= 8.0]
    if not early and ref.get("shots"):
        early = [{"text": ref["shots"][0].get("text", "")}]

    candidates = []
    for raw in early[:3]:
        line = _sanitize_line(raw.get("text", ""))
        if not line or line.startswith("[") or len(line) < 10:
            continue
        candidates.append(line[:190])
    if not candidates:
        candidates = [
            f"Đang cân nhắc {cats[0]}? Coi nhanh thông số và điểm nổi bật của [tên sản phẩm] nha.",
        ]

    drafts = []
    for idx, txt in enumerate(candidates[:3], 1):
        hid = f"{ref['slug'][:42]}_h{idx}".replace("-", "_")
        hid = re.sub(r"[^a-z0-9_-]", "", hid)[:60] or f"hook_{idx}"
        try:
            drafts.append(hooks.validate_hook({
                "id": hid,
                "text": txt,
                "hook_type": "pain" if "?" in txt else "spec_number",
                "platforms": ["tiktok", "shopee", "shorts"],
                "categories": cats,
                "status": "untested",
                "visual_cue": "Cầm sản phẩm ngang ngực, giữ 1-shot rõ nét ngay 3 giây đầu",
                "source_note": source_note,
            }))
        except ValueError:
            continue
    return drafts


def ingest_video_source(
    source_type: str,
    value: str | Path,
    *,
    category: str = "chung",
    pid: str = "",
    name: str = "",
    use_claude: bool = False,
    root=None,
    bridge=None,
    progress=None,
) -> dict:
    """Tải/đọc video thật -> đo cắt cảnh -> Whisper tiếng Việt -> lưu ref + rút công thức & hook."""
    def say(msg: str) -> None:
        if progress:
            progress(msg)

    root_path = _root(root)
    st = (source_type or "").strip().lower()
    if st not in ("url", "file"):
        raise ValueError("source_type chỉ nhận 'url' hoặc 'file'")

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        if st == "url":
            say("Đang tải video từ Link bằng yt-dlp...")
            mp4, meta = download_video_url(str(value), tmp)
            slug = auto_slug(meta.get("url") or str(value), prefix="url")
            src_label = meta.get("url") or str(value)
        else:
            src_path = validate_video_file(value)
            mp4 = src_path
            meta = {"url": "", "title": src_path.stem, "channel": src_path.stem, "view_count": 0}
            slug = auto_slug(str(src_path), prefix="mp4")
            src_label = str(src_path)

        say("Đang đo nhịp cắt cảnh (ffmpeg)...")
        probe = probe_video(mp4)

        say("Đang tách âm thanh & phiên âm tiếng Việt...")
        segs, tx_note = transcribe_video(mp4, tmp)

    ref = _build_ref(slug, src_label, category, probe, segs, meta)
    store.atomic_write_json(root_path / "analysis" / "refs" / slug / "ref.json", ref)

    clean_pid = patterns._key(pid, "công thức") if isinstance(pid, str) and pid.strip() else f"hoc-{slug}"[:60]
    clean_name = (name or "").strip()[:120] or f"Học từ {(meta.get('title') or slug)[:60]}"

    used_claude = False
    pat_draft = None
    if use_claude and bridge is not None:
        say("Claude đang tổng hợp công thức từ video vừa phân tích...")
        try:
            pat_draft = pattern_ingest.synthesize_pattern_with_claude(
                [slug], clean_pid, clean_name, category=ref["category"], root=root_path, bridge=bridge,
            )
            used_claude = True
        except Exception as e:
            tx_note = f"{tx_note} (Claude fallback cục bộ: {str(e)[:60]})"

    if pat_draft is None:
        base = pattern_ingest.draft_pattern_from_refs([slug], clean_pid, clean_name, category=ref["category"], root=root_path)
        asl = float(ref.get("asl_s") or 3.0)
        base["pace_hint"] = "sat" if asl <= 4.2 else "gon"
        base["platforms"] = ["tiktok", "shopee", "shorts"]
        base["status"] = "draft"
        base["shot_mode_hint"] = "one_shot" if len(ref.get("shots") or []) <= 6 else "multi_cut"
        early = [s for s in segs if float(s.get("start", 99)) <= 6.0]
        clean_open = _sanitize_line(early[0]["text"]) if early else ""
        if clean_open and not clean_open.startswith("[") and 12 <= len(clean_open) <= 180:
            base["hooks"] = [clean_open, base["hooks"][0]]
        base["style_notes"] = [
            f"Rút từ `{slug}` ({ref['duration_s']}s · {ref['shot_count']} cảnh · ASL {asl}s)",
            "Giữ thông số đúng theo facts và sạch cụm chứng thực cá nhân",
        ]
        pat_draft = patterns.validate_pattern(base, pid=clean_pid)

    hook_drafts = _draft_hooks_from_segments(ref, segs)
    return {
        "ref": ref,
        "pattern_draft": pat_draft,
        "hook_drafts": hook_drafts,
        "used_claude": used_claude,
        "transcript_note": tx_note,
    }
