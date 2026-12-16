"""Một lệnh: shots.json -> video TikTok hoàn chỉnh (giọng, render từng cảnh, dựng).

  python run_video.py ../videos/skn-22s-01/shots.json
Kết quả: videos/<id>/<id>.mp4. Mỗi cảnh lưu ở videos/<id>/work/; chạy lại thì bỏ qua phần đã có
(xóa file của cảnh nào để render lại cảnh đó). Tự bật ComfyUI nếu chưa chạy và tắt khi xong.
Luôn kèm comfy_idle_watch.py chạy nền: ComfyUI rảnh 15 phút thì dỡ model, 20 phút thì tắt (cả khi --keep-comfy).
"""
import argparse
import atexit
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request

import bgm
import broll_render
import cfg
import moods
import pace
import validate_shots
import word_align
from assets import fill, keyframe_path, pose_text
from gen_talk import duration, speech_span, trim
from progress import Progress

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = cfg.data_root()
COMFY = cfg.comfy_url()
COMFY_DIR = cfg.comfy_dir()
COMFY_ARGS = (["-u", "main.py", "--listen", "127.0.0.1", "--port", str(cfg.comfy_port())]
              + (["--use-sage-attention"] if cfg.comfy_sage() else []) + ["--fast", "fp16_accumulation"])
VOX_PY = cfg.vox_py()
WHISPER_PY = cfg.whisper_py()
VO_AT = 0.15          # giọng đọc vào sau đầu cảnh
ACTION_MAX = 5.0      # 81 khung @16 fps
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8", "HF_HUB_OFFLINE": "1"}


def rel(p: str) -> str:
    return os.path.join(ROOT, p)


def load(p: str) -> dict:
    with open(rel(p), encoding="utf-8") as f:
        return json.load(f)


def run(cmd: list[str], log: str) -> str:
    t = time.time()
    with open(log, "w", encoding="utf-8") as f:
        r = subprocess.run(cmd, cwd=HERE, env=ENV, stdout=f, stderr=subprocess.STDOUT)
    with open(log, encoding="utf-8", errors="replace") as f:
        text = f.read()
    if r.returncode:
        raise SystemExit(f"Lỗi ({os.path.basename(log)}):\n{text[-2000:]}")
    print(f"    {time.time() - t:.0f}s", flush=True)
    return text


def comfy_up() -> bool:
    try:
        urllib.request.urlopen(COMFY + "/system_stats", timeout=2)
        return True
    except Exception:
        return False


def comfy_free() -> None:
    req = urllib.request.Request(COMFY + "/free", data=json.dumps({"unload_models": True, "free_memory": True}).encode(),
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=30)
    time.sleep(3)


def comfy_watch() -> None:
    """Chạy nền comfy_idle_watch.py (rảnh 15p dỡ model, 20p tắt ComfyUI); đã có bản chạy thì nó tự thoát."""
    subprocess.Popen([sys.executable, os.path.join(HERE, "comfy_idle_watch.py")], cwd=HERE,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)


def comfy_start(log: str) -> subprocess.Popen:
    print("Bật ComfyUI...", flush=True)
    p = subprocess.Popen([os.path.join(COMFY_DIR, r".venv\Scripts\python.exe"), *COMFY_ARGS], cwd=COMFY_DIR,
                         stdout=open(log, "w", encoding="utf-8"), stderr=subprocess.STDOUT)
    comfy_watch()
    atexit.register(comfy_stop, p)  # kể cả khi script dừng vì lỗi
    for _ in range(240):
        if comfy_up():
            return p
        if p.poll() is not None:
            raise SystemExit(f"ComfyUI thoát sớm, xem {log}")
        time.sleep(1)
    raise SystemExit("ComfyUI không lên sau 4 phút")


def comfy_stop(p: subprocess.Popen) -> None:
    """Tắt cả cây process: venv python.exe chỉ là launcher, ComfyUI thật là process con (giữ ~14 GB RAM)."""
    if p.poll() is None:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True)


def voices(v: dict, char: dict, work: str, pr: "Progress | None" = None, *, fast_draft: bool = False) -> None:
    """Giọng chạy một lô cho mọi câu thiếu, nên tiến độ chỉ có mốc đầu lô / kiểm chữ, không theo từng câu."""
    pr = pr or Progress(None)
    vdir = os.path.join(work, "voice")
    # câu của cảnh talk phải lọt 1 cửa sổ InfiniteTalk (validate_shots.TALK_MAX); pick_voice chọn bản trong giới hạn này
    lines = moods.voice_lines(v["shots"], char["voice"], ROOT, validate_shots.TALK_MAX)
    todo = [j for j in lines if not os.path.exists(os.path.join(vdir, j["id"] + ".wav"))]
    if not todo:
        pr.update(stage="voice", step=len(lines), total=len(lines), shot=None, type=None, message="dùng lại giọng có sẵn")
        return
    pr.update(stage="voice", step=len(lines) - len(todo), total=len(lines), shot=None, type=None,
              message=f"đang tạo giọng ({len(todo)} câu)")
    os.makedirs(vdir, exist_ok=True)
    batch = os.path.join(vdir, "lines.json")
    with open(batch, "w", encoding="utf-8") as f:
        json.dump([{**j, "ref_wav": rel(j["ref_wav"])} if "ref_wav" in j else j for j in todo], f, ensure_ascii=False)
    if comfy_up():
        comfy_free()  # VoxCPM cần VRAM
    vc = char["voice"]
    if vc.get("pick") == "emotion":
        vc = {**vc, "pick": "lively"}  # pick_voice chọn bản như lively
    seeds = ["1"] if fast_draft else ["1", "2", "3"]
    print(f"Giọng: {len(todo)} câu x {len(seeds)} seed (VoxCPM2)", flush=True)
    run([VOX_PY, "-I", "gen_voice.py", "--ref-wav", rel(vc["ref_wav"]), "--ref-text", vc["ref_text"],
         "--batch", batch, "--out-dir", vdir, "--seeds", *seeds, "--no-clone"], os.path.join(work, "log_voice.txt"))
    print("Kiểm chữ (Whisper)", flush=True)
    pr.update(stage="voice", message="kiểm chữ giọng đọc")
    out = run([WHISPER_PY, "-I", "pick_voice.py", "--batch", batch, "--dir", vdir, "--style", vc.get("pick", "lively"),
               "--speed", str(vc.get("speed", 1.0))],
              os.path.join(work, "log_pick.txt"))
    print("   ", out.strip().splitlines()[-1], flush=True)


def speech_bounds(wav: str) -> "tuple[float, float] | None":
    """Mốc (đầu, cuối) của lời trong wav (silencedetect -40 dB, lặng >= 0,06 s); toàn lặng thì None."""
    d = duration(wav)
    log = subprocess.run(["ffmpeg", "-hide_banner", "-i", wav, "-af", "silencedetect=noise=-40dB:d=0.06", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    ss = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", log)]
    se = [float(x) for x in re.findall(r"silence_end: (-?[\d.]+)", log)]
    lead = bool(ss) and ss[0] <= 0.01
    if lead and (not se or se[0] >= d - 0.03):
        return None
    st = se[0] if lead else 0.0
    en = ss[-1] if ss and ss[-1] > st and (len(ss) > len(se) or se[-1] >= d - 0.03) else d
    return (st, en) if en > st else None


def keyframe(v: dict, char: dict, name: str) -> tuple[str, str]:
    """(đường dẫn ảnh, mô tả tư thế; {product} = product.look) theo nhân vật × bối cảnh × sản phẩm của video."""
    loc = char["locations"][v["location"]]
    return keyframe_path(v["char"], v["location"], v.get("product", ""), name), pose_text(char, loc, name)


def lib_path(char: str, loc: str, product: str, action: str, cat: dict) -> str:
    """Clip thư viện: không có sản phẩm thì dùng chung, có {product} thì lưu riêng theo sản phẩm."""
    sub = f"{product}/" if "{product}" in cat["actions"][action]["prompt"] else ""
    return f"chars/{char}/library/{loc}/{sub}{action}.mp4"


def talk_prompt(v: dict, loc: dict, char: dict, prod: dict, s: dict) -> str:
    pose = keyframe(v, char, s["keyframe"])[1].replace("{product}", prod["look"])
    return (f"{loc['prompt']} A {char['look']} {pose}. "
            f"{char['talk']['style']} {s.get('direction', '')}").strip()


def action_prompt(v: dict, loc: dict, char: dict, prod: dict, cat: dict, s: dict) -> str:
    noun = next(iter(prod.get("skus", {}).values()), {}).get("noun", "product")  # sku đầu tiên = sản phẩm chính
    act = fill(cat["actions"][s["action"]]["prompt"].replace("{product}", noun), char, loc)
    pose = keyframe(v, char, s["keyframe"])[1].replace("{product}", prod["look"])
    return f"{loc['prompt']} A {char['look']} {pose}. {char['action']['silent']} {act}"


def insert_clip(prod: dict, s: dict, dur: float, size: list[int], out: str) -> None:
    r = prod["refs"][s["ref"]]
    x, y, w, h = r["crop"]
    W, H = size
    n = int(round(dur * 25))
    z = "1+0.12*on/{n}" if s.get("move", "zoom_in") == "zoom_in" else "1.12"
    vf = (f"crop={w}:{h}:{x}:{y},scale={2 * W}:{2 * H}:force_original_aspect_ratio=increase,crop={2 * W}:{2 * H},"
          f"zoompan=z='{z.format(n=n)}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={n}:s={W}x{H}:fps=25")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", rel(r["image"]), "-vf", vf, "-frames:v", str(n),
                    "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", out], check=True)


def write_caption(cap_path: str, v: dict, prod: dict) -> None:
    """Ghi caption.txt (tên, ngành nếu có, disclaimer nếu có); không crash khi thiếu disclaimer."""
    first = v["shots"][0] if v.get("shots") else {}
    hook = (first.get("line") or first.get("vo") or "").strip()
    cat = (prod.get("category") or "").strip()
    head = f"{prod['name']}: {cat}." if cat else prod["name"]
    lines = [hook, "", head]
    disc = (prod.get("disclaimer") or "").strip()
    if disc:
        lines.append(disc)
    lines.append("")
    with open(cap_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("shots")
    ap.add_argument("--keep-comfy", action="store_true", help="không tắt ComfyUI khi xong")
    ap.add_argument("--progress", help="ghi ảnh chụp tiến độ (JSON) ra file này; bỏ trống thì không ghi gì")
    a = ap.parse_args()
    pr = Progress(a.progress)
    try:
        build(a, pr)
    except BaseException as e:  # cả SystemExit từ run()/validate và Ctrl+C: ghi lỗi rồi ném tiếp như cũ
        pr.fail(str(e) or type(e).__name__)
        raise


def build(a: argparse.Namespace, pr: Progress) -> None:
    pr.update(stage="validate", message="Đọc kịch bản")
    if validate_shots.main(a.shots):
        raise SystemExit("shots.json chưa hợp lệ")
    with open(a.shots, encoding="utf-8") as f:
        v = json.load(f)
    char = load(f"chars/{v['char']}/char.json")
    prod = load(f"products/{v['product']}/product.json")
    cat = load("actions/catalog.json")
    loc = char["locations"][v["location"]]
    vdir = os.path.dirname(os.path.abspath(a.shots))
    work = os.path.join(vdir, "work")
    sdir = os.path.join(work, "shots")
    os.makedirs(sdir, exist_ok=True)
    t0 = time.time()
    if comfy_up():
        comfy_watch()  # ComfyUI bật sẵn từ trước: vẫn canh để tự dỡ/tắt khi rảnh

    opts = v.get("render_opts") if isinstance(v.get("render_opts"), dict) else None
    fast_draft = bool(opts and opts.get("fast_draft"))
    enc_pref = (opts or {}).get("encoder", "auto")
    interp_pref = (opts or {}).get("interp", "auto")
    target_size = ([1080, 1920] if opts and opts.get("resolution") == "1080p"
                   else [720, 1280] if opts and opts.get("resolution") == "720p"
                   else v["size"])

    voices(v, char, work, pr, fast_draft=fast_draft)

    started = None
    info = {}
    # talk trước (giữ bản vá InfiniteTalk trong bộ nhớ), rồi action/library, insert/broll không cần GPU
    # (ugc_studio/render.py pipeline_order phải giữ đúng thứ tự này: step của tiến độ đếm theo nó)
    order = sorted(v["shots"], key=lambda s: {"talk": 0, "action": 1, "library": 1, "insert": 2, "broll": 2}[s["type"]])
    for i, s in enumerate(order, 1):
        sid, typ = s["id"], s["type"]
        clip = os.path.join(sdir, f"{sid}.mp4")
        voice = os.path.join(work, "voice", f"{sid}.wav")
        pr.update(stage="render", step=i, total=len(order), shot=sid, type=typ,
                  message="dùng lại cảnh có sẵn" if os.path.exists(clip) else "đang render")
        if typ == "talk":
            vo_wav = os.path.join(sdir, f"{sid}.wav")
            if not os.path.exists(clip):
                if started is None and not comfy_up():
                    started = comfy_start(os.path.join(work, "log_comfy.txt"))
                talk_steps = 4 if fast_draft else int(char["talk"]["steps"])
                print(f"[{sid}] talk: {s['line']}", flush=True)
                run([sys.executable, "gen_talk.py", "--image", rel(keyframe(v, char, s["keyframe"])[0]), "--audio", voice,
                     "--trim-silence", "--prompt", talk_prompt(v, loc, char, prod, s), "--seed", str(char["talk"]["seed"]),
                     "--steps", str(talk_steps), "--audio-scale", str(char["talk"]["audio_scale"]),
                     "--encoder", enc_pref, "--out", clip], os.path.join(work, f"log_{sid}.txt"))
                subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", clip, "-vn", "-ac", "1", vo_wav], check=True)
            info[sid] = {"dur": duration(clip), "voice": vo_wav, "voice_at": 0.0}
            pr.update(message="xong cảnh")
            continue

        # giọng đọc đè: bỏ lặng đầu/cuối rồi đặt sau đầu cảnh VO_AT giây
        vo_wav = os.path.join(sdir, f"{sid}_vo.wav")
        if not os.path.exists(vo_wav):
            st, en = speech_span(voice, duration(voice), lead=0.0, tail=0.15)
            shutil.copy(trim(voice, st, en), vo_wav)
        dur = round(max(s["dur"], duration(vo_wav) + VO_AT + 0.35), 2)
        if typ in ("action", "library") and dur > ACTION_MAX:
            print(f"[{sid}] CẢNH BÁO: giọng dài, cảnh cần {dur}s > {ACTION_MAX}s; cắt còn {ACTION_MAX}s", flush=True)
            dur = ACTION_MAX
        if not os.path.exists(clip):
            if typ == "insert":
                print(f"[{sid}] insert {s['ref']} {dur}s", flush=True)
                insert_clip(prod, s, dur, target_size, clip)
            elif typ == "broll":
                br_key = s.get("broll")
                if br_key and (prod.get("broll") or {}).get(br_key):
                    src_rel = prod["broll"][br_key]["video"]
                    print(f"[{sid}] broll clip {br_key} {dur}s", flush=True)
                    broll_render.render_broll_clip(rel(src_rel), dur, target_size, clip, encoder=enc_pref)
                else:
                    skus = prod.get("skus") or {}
                    sku_key = s.get("sku") or next(iter(skus))
                    sku_rel = skus[sku_key]["ref"]
                    print(f"[{sid}] broll sku {sku_key} {dur}s", flush=True)
                    broll_render.render_sku_showcase(rel(sku_rel), dur, target_size, clip,
                                                     move=s.get("move", "zoom_in"), encoder=enc_pref)
            else:
                lib = rel(lib_path(v["char"], v["location"], v["product"], s["action"], cat)) if typ == "library" else None
                if lib and os.path.exists(lib) and duration(lib) >= dur - 0.05:
                    print(f"[{sid}] library: dùng lại {os.path.relpath(lib, ROOT)}", flush=True)
                    shutil.copy(lib, clip)
                else:
                    if started is None and not comfy_up():
                        started = comfy_start(os.path.join(work, "log_comfy.txt"))
                    print(f"[{sid}] {typ} {s['action']} {dur}s", flush=True)
                    run([sys.executable, "gen_action.py", "--image", rel(keyframe(v, char, s["keyframe"])[0]),
                         "--prompt", action_prompt(v, loc, char, prod, cat, s), "--seconds", str(min(ACTION_MAX, dur + 0.2)),
                         "--seed", str(char["action"]["seed"]), "--interp", interp_pref, "--encoder", enc_pref,
                         "--out", clip], os.path.join(work, f"log_{sid}.txt"))
                    if lib:
                        os.makedirs(os.path.dirname(lib), exist_ok=True)
                        shutil.copy(clip, lib)
        info[sid] = {"dur": min(dur, duration(clip)), "voice": vo_wav, "voice_at": VO_AT}
        pr.update(message="xong cảnh")

    if started is not None and a.keep_comfy:
        atexit.unregister(comfy_stop)

    pk = pace.pace_of(v)
    t, shots = 0.0, []
    for s in v["shots"]:
        i = info[s["id"]]
        i = {**i, "vin": 0.0, "ain": 0.0}
        if pk != "vua":  # cắt lặng đầu/cuối theo mốc lời; không đo được lời thì giữ nguyên cảnh như `vua`
            sb = speech_bounds(i["voice"])
            r = sb and pace.tighten({"type": s["type"], "len": duration(i["voice"]), "st": sb[0], "en": sb[1]},
                                    pace.GAP[pk])
            if r:
                i = {**i, "dur": r["dur"], "vin": r["vin"], "ain": r["ain"], "voice_at": 0.0}
        shots.append({"id": s["id"], "type": s["type"], "video": os.path.join(sdir, f"{s['id']}.mp4"), "start": round(t, 3),
                      "dur": round(i["dur"], 3), "voice": i["voice"], "voice_at": i["voice_at"],
                      "vin": round(i["vin"], 3), "ain": round(i["ain"], 3), "caption": s.get("line") or s.get("vo")})
        t += i["dur"]

    # Word-level alignment cho karaoke ASS
    if opts and opts.get("subtitle_style", "karaoke") == "karaoke":
        wjobs = [
            {
                "id": sh["id"], "wav": sh["voice"], "text": sh.get("caption") or "",
                "clip_start": sh["start"], "clip_dur": sh["dur"],
                "ain": sh["ain"], "voice_at": sh["voice_at"],
            }
            for sh in shots if (sh.get("caption") or "").strip()
        ]
        wmap = word_align.align_timeline_words(wjobs, whisper_py=WHISPER_PY, cache_dir=work)
        for sh in shots:
            if sh["id"] in wmap:
                sh["words"] = wmap[sh["id"]]

    # Chuẩn bị thẻ SKU PiP + BGM nếu có trong render_opts
    tl_extra: dict = {}
    if opts is not None:
        tl_extra["render_opts"] = opts
        if opts.get("bgm"):
            bp = bgm.resolve_bgm(opts["bgm"], ROOT)
            if bp:
                tl_extra["bgm_path"] = str(bp)
        if opts.get("sku_pip"):
            skus = prod.get("skus") or {}
            first_sku = next(iter(skus.values()), None)
            if isinstance(first_sku, dict) and first_sku.get("ref") and os.path.isfile(rel(first_sku["ref"])):
                pip_out = os.path.join(work, "overlay", "sku_pip.png")
                broll_render.build_pip_card(rel(first_sku["ref"]), pip_out, canvas_w=int(target_size[0]))
                tl_extra["sku_pip_png"] = pip_out

    with open(os.path.join(work, "timeline.json"), "w", encoding="utf-8") as f:
        json.dump({"size": target_size, "overlays": v.get("overlays", []), "shots": shots, **tl_extra}, f, ensure_ascii=False, indent=1)

    import assemble
    out = os.path.join(vdir, f"{v['id']}.mp4")
    pr.update(stage="assemble", shot=None, type=None, message="Đang dựng video")
    assemble.assemble(work, rel(char["voice"]["roomtone"]), out)
    # caption để dán khi đăng: khuyến cáo bắt buộc nằm ở đây, không chèn vào hình
    cap = os.path.join(vdir, "caption.txt")
    if not os.path.exists(cap):
        write_caption(cap, v, prod)
    pr.done()
    for s in shots:
        print(f"  {s['start']:5.1f}–{s['start'] + s['dur']:5.1f} {s['id']} {s['type']}")
    print(f"Khi đăng: dán {os.path.relpath(cap, ROOT)} vào mô tả và bật 'Nội dung do AI tạo'.")
    print(f"Tổng thời gian: {(time.time() - t0) / 60:.1f} phút")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
