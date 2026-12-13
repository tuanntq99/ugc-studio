"""ComfyUI trên máy (127.0.0.1:8188): trạng thái, RAM, dỡ model, tắt an toàn, bật comfy_idle_watch.py."""
import json
import logging
import re
import socket
import subprocess
import urllib.request

from . import paths

log = logging.getLogger(__name__)
BASE = "http://127.0.0.1:8188"
PORT = 8188
WATCH_LOCK = 48188   # comfy_idle_watch.py giữ cổng này (chỉ bind, không listen)
_NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


FREE_MIN, KILL_MIN = 15, 20   # mặc định, khớp comfy_idle_watch.py


class ComfyBusy(Exception):
    """ComfyUI đang có việc hoặc app đang render: không tắt."""


def minute_ok(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 1 <= v <= 240


def minutes() -> tuple[int, int]:
    """(phút tự dỡ, phút tự tắt) đọc thẳng settings.json (cùng file api.settings_path(), tránh vòng import)."""
    try:
        d = json.loads((paths.APP_ROOT / "settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = None
    if isinstance(d, dict):
        f, k = d.get("comfy_free_min", FREE_MIN), d.get("comfy_kill_min", KILL_MIN)
        if minute_ok(f) and minute_ok(k) and k > f:
            return f, k
    return FREE_MIN, KILL_MIN


def _http_json(path: str, timeout: float) -> dict:
    with urllib.request.urlopen(BASE + path, timeout=timeout) as r:
        return json.load(r)


def _http_post(path: str, body: dict, timeout: float) -> None:
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout):
        pass


def _out(run, argv) -> str:
    try:
        return run(argv, capture_output=True, text=True, timeout=5, creationflags=_NOWIN, shell=False).stdout or ""
    except (OSError, subprocess.SubprocessError):
        return ""


def listening_pids(port: int, *, run=subprocess.run) -> set[int]:
    pids = set()
    for proto in ("TCP", "TCPv6"):
        for ln in _out(run, ["netstat", "-ano", "-p", proto]).splitlines():
            p = ln.split()
            if len(p) >= 5 and p[3] == "LISTENING" and p[1].rsplit(":", 1)[-1] == str(port) and p[4].isdigit():
                if int(p[4]) > 0:
                    pids.add(int(p[4]))
    return pids


def working_set_gb(pid: int, *, run=subprocess.run) -> float | None:
    out = _out(run, ["tasklist", "/FI", f"PID eq {int(pid)}", "/FO", "CSV", "/NH"]).strip()
    cols = re.findall(r'"([^"]*)"', out)
    if len(cols) < 5 or cols[1] != str(pid):
        return None
    digits = re.sub(r"\D", "", cols[-1])
    return int(digits) / 1024**2 if digits else None


def watcher_running() -> bool:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", WATCH_LOCK))
        return False
    except OSError:
        return True
    finally:
        s.close()


def _queue_len(http) -> int | None:
    try:
        q = http("/queue", 2)
        return len(q.get("queue_running") or []) + len(q.get("queue_pending") or [])
    except (OSError, ValueError, AttributeError):
        return None


def status(*, http=_http_json, run=subprocess.run, watcher_up=watcher_running) -> dict:
    try:
        http("/system_stats", 1)
    except (OSError, ValueError):
        return {"state": "off", "ram_gb": None, "queue": 0, "watcher": watcher_up()}
    n = _queue_len(http)
    ram = [g for g in (working_set_gb(p, run=run) for p in listening_pids(PORT, run=run)) if g is not None]
    return {"state": "busy" if n is None or n > 0 else "idle", "ram_gb": round(sum(ram), 2) if ram else None,
            "queue": n or 0, "watcher": watcher_up()}


def free(*, http=_http_post) -> None:
    http("/free", {"unload_models": True, "free_memory": True}, 30)


def stop(*, render_active: bool, http=_http_json, run=subprocess.run) -> int:
    if render_active:
        raise ComfyBusy("App đang render")
    n = _queue_len(http)
    if n is None or n > 0:
        raise ComfyBusy("ComfyUI đang có việc")
    pids = listening_pids(PORT, run=run)
    for pid in sorted(pids):
        _out(run, ["taskkill", "/T", "/F", "/PID", str(pid)])
    log.info("tắt ComfyUI PID %s", sorted(pids))
    return len(pids)


def ensure_watcher(free_min: int, kill_min: int, *, popen=subprocess.Popen, watcher_up=watcher_running) -> bool:
    if watcher_up():
        return False
    from .render import pipeline_env, pipeline_python
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | _NOWIN
    popen([pipeline_python(), str(paths.SCRIPTS / "comfy_idle_watch.py"),
           "--free-min", str(int(free_min)), "--kill-min", str(int(kill_min))],
          cwd=str(paths.SCRIPTS), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
          creationflags=flags, env=pipeline_env(), shell=False)
    return True
