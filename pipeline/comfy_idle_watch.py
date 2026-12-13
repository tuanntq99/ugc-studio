"""Canh ComfyUI rảnh: quá FREE_MIN phút không có job thì dỡ model khỏi RAM (/free),
quá KILL_MIN phút thì tắt hẳn. Thoát khi ComfyUI đã tắt. Chỉ chạy 1 bản cùng lúc.

  python comfy_idle_watch.py            # chạy tay, ví dụ khi bật ComfyUI không qua run_video.py
  python comfy_idle_watch.py --free-min 15 --kill-min 20
run_video.py tự bật script này (chạy nền, không cửa sổ). Log: %TEMP%\\comfy_idle_watch.log
"""
import argparse
import json
import os
import socket
import subprocess
import time
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402

COMFY = cfg.comfy_url()
PORT = cfg.comfy_port()
LOCK_PORT = 48188  # giữ cổng này = đang có 1 bản watcher chạy
LOG = os.path.join(os.environ.get("TEMP", "."), "comfy_idle_watch.log")


def log(msg: str) -> None:
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")


def get(path: str):
    with urllib.request.urlopen(COMFY + path, timeout=5) as r:
        return json.load(r)


def activity():
    """(đang bận?, id job mới nhất) hoặc None nếu ComfyUI không trả lời."""
    try:
        q = get("/queue")
        h = get("/history?max_items=1")
    except Exception:
        return None
    return bool(q.get("queue_running") or q.get("queue_pending")), next(iter(h), None)


def free() -> None:
    req = urllib.request.Request(COMFY + "/free", data=b'{"unload_models":true,"free_memory":true}',
                                 headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=30)


def kill() -> None:
    """Tắt process đang nghe cổng ComfyUI (thật); launcher venv tự thoát theo."""
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True).stdout
    pids = {ln.split()[-1] for ln in out.splitlines()
            if "LISTENING" in ln and ln.split()[1].endswith(f":{PORT}")}
    for pid in pids:
        subprocess.run(["taskkill", "/T", "/F", "/PID", pid], capture_output=True)
    log(f"tắt ComfyUI (PID {', '.join(pids) or '?'})")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--free-min", type=float, default=15)
    ap.add_argument("--kill-min", type=float, default=20)
    ap.add_argument("--poll", type=float, default=30, help="giây giữa 2 lần kiểm tra")
    a = ap.parse_args()

    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", LOCK_PORT))
    except OSError:
        return  # đã có watcher khác

    deadline = time.time() + 300  # chờ ComfyUI lên tối đa 5 phút
    while activity() is None:
        if time.time() > deadline:
            log("ComfyUI không lên sau 5 phút, thoát")
            return
        time.sleep(5)
    log(f"bắt đầu canh (dỡ model sau {a.free_min:g}p, tắt sau {a.kill_min:g}p rảnh)")

    last_active, last_job, freed = time.time(), None, False
    while True:
        st = activity()
        if st is None:
            log("ComfyUI đã tắt, thoát")
            return
        busy, job = st
        if busy or job != last_job:
            last_active, last_job, freed = time.time(), job, False
        idle = (time.time() - last_active) / 60
        if idle >= a.kill_min:
            kill()
            return
        if idle >= a.free_min and not freed:
            try:
                free()
                log(f"rảnh {idle:.0f}p: đã dỡ model")
            except Exception as e:
                log(f"dỡ model lỗi: {e}")
            freed = True
        time.sleep(a.poll)


if __name__ == "__main__":
    main()
