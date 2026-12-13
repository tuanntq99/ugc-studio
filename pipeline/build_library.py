"""Render sẵn thư viện clip phản ứng (không có sản phẩm) cho một nhân vật ở một bối cảnh.

  python build_library.py --char linh --location vanity            # mọi hành động library chưa có file
  python build_library.py --char linh --location vanity --only wave,wow --force
Clip lưu ở chars/<c>/library/<loc>/<tên>.mp4 (5 s, 25 fps), video nào dùng shot type "library" sẽ lấy lại.
Cuối cùng ghép ảnh xem nhanh chars/<c>/library/<loc>/_sheet.jpg (3 khung mỗi clip, mỗi hàng một clip).
"""
import argparse
import os
import subprocess
import sys
import time

from assets import fill
from run_video import ACTION_MAX, ROOT, comfy_start, comfy_stop, comfy_up, keyframe, lib_path, load, rel, run


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--char", required=True)
    ap.add_argument("--location", required=True)
    ap.add_argument("--only", default="", help="danh sách tên, cách nhau bằng dấu phẩy")
    ap.add_argument("--force", action="store_true", help="render lại cả clip đã có")
    a = ap.parse_args()
    char, cat = load(f"chars/{a.char}/char.json"), load("actions/catalog.json")
    loc = char["locations"][a.location]
    names = [n for n, x in cat["actions"].items() if x["type"] == "library" and "{product}" not in x["prompt"]]
    if a.only:
        names = [n for n in names if n in a.only.split(",")]
    logdir = rel(f"chars/{a.char}/library/{a.location}/logs")
    os.makedirs(logdir, exist_ok=True)

    started, t0, done = None, time.time(), []
    for n in names:
        out = rel(lib_path(a.char, a.location, "", n, cat))
        done.append((n, out))
        if os.path.exists(out) and not a.force:
            print(f"[{n}] đã có", flush=True)
            continue
        if started is None and not comfy_up():
            started = comfy_start(os.path.join(logdir, "comfy.txt"))
        act = cat["actions"][n]
        image, pose = keyframe({"char": a.char, "location": a.location, "product": ""}, char, act.get("keyframe", "free"))
        prompt = f"{loc['prompt']} A {char['look']} {pose}. {char['action']['silent']} {fill(act['prompt'], char, loc)}"
        print(f"[{n}] render {ACTION_MAX}s", flush=True)
        run([sys.executable, "gen_action.py", "--image", rel(image), "--prompt", prompt,
             "--seconds", str(ACTION_MAX), "--seed", str(char["action"]["seed"]), "--out", out],
            os.path.join(logdir, f"{n}.txt"))
    if started is not None:
        comfy_stop(started)

    rows = []
    for n, out in done:
        if os.path.exists(out):
            rows.append(out)
    if rows:
        inputs = sum([["-i", r] for r in rows], [])
        fc = "".join(f"[{i}:v]select='eq(n\\,10)+eq(n\\,60)+eq(n\\,115)',scale=180:-1,tile=3x1[r{i}];"
                     for i in range(len(rows)))
        fc += "".join(f"[r{i}]" for i in range(len(rows))) + f"vstack={len(rows)}" if len(rows) > 1 else "[r0]null"
        sheet = rel(f"chars/{a.char}/library/{a.location}/_sheet.jpg")
        subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", fc, "-frames:v", "1", sheet],
                       check=True)
        print("Xem nhanh:", os.path.relpath(sheet, ROOT))
    print(f"Xong {len(rows)} clip, {(time.time() - t0) / 60:.1f} phút", flush=True)


if __name__ == "__main__":
    main()
