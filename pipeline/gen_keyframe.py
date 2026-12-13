"""Tạo khung đầu mới từ khung đầu có sẵn: Wan I2V làm một chuyển động ngắn, lấy khung cuối (PNG gốc, không nén).

Giữ mặt/đồ/bối cảnh vì cùng xuất phát từ một ảnh; không cần model sửa ảnh riêng.
  python gen_keyframe.py --image start.jpg --prompt "She puts the bottle down on the table" --out ../chars/linh/keyframes/table.png
In thêm ảnh xem nhanh 4 khung cuối (<out>_pick.jpg) để chọn khung khác bằng --index nếu khung cuối bị nhòe.
"""
import argparse
import os
import shutil
import subprocess
import time

from gen_action import build
from gen_video import frames_of, queue, upload


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--frames", type=int, default=49, help="4k+1; 49 = 3 s @16 fps")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--index", type=int, default=-1, help="khung lấy ra (mặc định khung cuối)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    prefix = f"kf_{int(time.time())}"
    queue(build(upload(a.image), a.prompt, 480, 832, a.frames, a.seed, 4, prefix))
    frames = frames_of(prefix)
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    shutil.copy(frames[a.index], a.out)
    pick = os.path.splitext(a.out)[0] + "_pick.jpg"
    tail = frames[-13::4]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *sum([["-i", f] for f in tail], []), "-filter_complex",
                    "".join(f"[{i}:v]scale=240:-1[s{i}];" for i in range(len(tail)))
                    + "".join(f"[s{i}]" for i in range(len(tail))) + f"hstack={len(tail)}", pick], check=True)
    print(f"-> {a.out} (khung {a.index} / {len(frames)}), xem {pick}", flush=True)


if __name__ == "__main__":
    main()
