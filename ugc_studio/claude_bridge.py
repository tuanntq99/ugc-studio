"""Gọi `claude -p` lấy JSON theo schema (bản tối thiểu, Task 1).

Cách tìm claude và lọc biến bí mật học theo LumReels `generator/claude.mjs` (MIT).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from .paths import APP_TMP

MAX_TURNS = 8
_SECRET = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL)", re.I)
_KEEP = {"CLAUDE_CODE_OAUTH_TOKEN"}


MESSAGES = {
    "schema": "Claude trả về dữ liệu sai định dạng. Hãy thử lại.",
    "timeout": "Claude chạy quá lâu nên đã bị dừng. Hãy thử lại.",
    "cancelled": "Đã hủy theo yêu cầu.",
    "rate_limit": "Đã hết lượt dùng Claude tạm thời. Hãy chờ đến khi được làm mới rồi thử lại.",
    "not_logged_in": "Chưa đăng nhập Claude. Mở terminal và chạy: claude auth login",
    "spawn": "Không chạy được lệnh claude. Kiểm tra đã cài Claude Code chưa.",
    "cli": "Claude báo lỗi khi chạy. Xem chi tiết trong nhật ký.",
    "network": "Lỗi mạng. Kiểm tra kết nối rồi thử lại.",
    "bad_key": "API key không dùng được. Vào Cài đặt → Claude để nhập lại.",
}

_KEY_IN_TEXT = re.compile(r"sk-ant-[A-Za-z0-9_-]+")


def redact(text):
    """Che mọi API key Anthropic trong chuỗi (lỗi CLI có thể lặp lại key)."""
    return _KEY_IN_TEXT.sub("sk-ant-…", text) if text else text


class BridgeError(Exception):
    def __init__(self, kind: str, message: str | None = None, detail: str | None = None):
        self.kind = kind
        self.message = message or MESSAGES.get(kind, kind)
        self.detail = redact(detail) if detail else None
        super().__init__(self.message)


@dataclass
class BridgeResult:
    ok: bool
    data: dict | None
    kind: str          # ok | schema | timeout | cancelled | rate_limit | not_logged_in | spawn | cli | network
    error: str | None
    seconds: float
    raw: str


def find_claude() -> list[str]:
    """Lệnh thật để chạy claude. Shim .cmd của npm được đọc để lấy đích thật (.exe hoặc cli.js)."""
    bin_ = os.environ.get("CLAUDE_BIN") or shutil.which("claude.exe") or shutil.which("claude.cmd") \
        or shutil.which("claude")
    if not bin_:
        raise FileNotFoundError("không tìm thấy lệnh claude")
    if bin_.lower().endswith(".cmd"):
        txt = Path(bin_).read_text(encoding="utf-8", errors="ignore")
        m = re.search(r"%~?dp0%?[\\/]([^\"'\r\n%]+?\.(?:c?js|mjs|exe))", txt, re.I)
        if m:
            target = str(Path(bin_).parent / m.group(1).lstrip("\\/"))
            return [target] if target.lower().endswith(".exe") else [shutil.which("node") or "node", target]
    return [bin_]


def clean_env(api_key: str | None = None) -> dict:
    """Env sạch cho `claude`. Có `api_key` (chế độ API key): dùng key, bỏ OAuth của chủ máy, config riêng."""
    env = {k: v for k, v in os.environ.items() if k in _KEEP or not _SECRET.search(k)}
    env.pop("ANTHROPIC_API_KEY", None)
    env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] = "1"   # không nạp CLAUDE.md toàn cục của người dùng (evidence Task 1)
    if api_key:
        # bỏ biến định tuyến (BASE_URL, AUTH_TOKEN, USE_BEDROCK/VERTEX...): key chỉ được tới api.anthropic.com (spec §3.2)
        for k in [k for k in env if k.upper().startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_"))]:
            env.pop(k)
        env["ANTHROPIC_API_KEY"] = api_key
        env.pop("CLAUDE_CODE_OAUTH_TOKEN", None)
        cfg = APP_TMP / "claude-apikey"   # tách khỏi ~/.claude của chủ máy (spike part6)
        cfg.mkdir(parents=True, exist_ok=True)
        env["CLAUDE_CONFIG_DIR"] = str(cfg)
    return env


def build_args(schema: dict, system: str, tools, add_dirs, max_turns: int = MAX_TURNS) -> list[str]:
    args = ["-p", "--output-format", "json", "--json-schema", json.dumps(schema, ensure_ascii=False),
            "--system-prompt", system, "--tools", ",".join(tools),
            "--setting-sources", "project", "--strict-mcp-config", "--no-session-persistence",
            "--max-turns", str(max_turns)]
    if tools:
        args += ["--allowedTools", ",".join(tools)]
    for d in add_dirs:
        args += ["--add-dir", str(d)]
    return args


def _classify(text: str) -> str:
    t = text.lower()
    if "rate limit" in t or "usage limit" in t or "limit reached" in t:
        return "rate_limit"
    if "not logged in" in t or "/login" in t or "invalid api key" in t or "authentication" in t:
        return "not_logged_in"
    return "cli"


def _kill_tree(p: subprocess.Popen) -> None:
    if os.name == "nt":
        try:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, timeout=10,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.SubprocessError):
            pass
    if p.poll() is None:
        try:
            p.kill()
        except OSError:
            pass


def _rate_limit_detail(msg: str) -> str:
    m = re.search(r"(?:resets?|try again)\s*(?:at|in|after|on)?\s*([^.\n]+)", msg, re.I)
    return f"{msg} (thử lại: {m.group(1).strip()})" if m else msg


def run_json(prompt: str, schema: dict, *, system: str = "", tools=(), add_dirs=(), timeout_s: int = 300,
             cancel: threading.Event | None = None, cmd: list[str] | None = None,
             cwd: Path | None = None, retries: int = 1, max_turns: int = MAX_TURNS,
             api_key: str | None = None) -> BridgeResult:
    """Chạy claude; chỉ thử lại (tối đa `retries` lần) khi kind == "schema". Timeout_s giới hạn tổng thời gian tất cả lần thử.

    `api_key` có giá trị → chế độ API key (spec Đợt 5 §3.3). Lỗi và raw luôn được che key."""
    t0 = time.monotonic()
    deadline = t0 + timeout_s
    remaining = timeout_s
    r = _run_once(prompt, schema, system, tools, add_dirs, remaining, cancel, cmd, cwd, max_turns, api_key)
    for _ in range(retries):
        if r.kind != "schema":
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return BridgeResult(False, None, "timeout", "timeout", time.monotonic() - t0, "")
        r = _run_once(prompt, schema, system, tools, add_dirs, remaining, cancel, cmd, cwd, max_turns, api_key)
    r.seconds = time.monotonic() - t0
    r.error, r.raw = redact(r.error), redact(r.raw)
    return r


def _run_once(prompt, schema, system, tools, add_dirs, timeout_s, cancel, cmd, cwd, max_turns=MAX_TURNS,
              api_key=None) -> BridgeResult:
    t0 = time.monotonic()
    cwd = Path(cwd or APP_TMP / "bridge")
    cwd.mkdir(parents=True, exist_ok=True)
    try:
        argv = (cmd or find_claude()) + build_args(schema, system, list(tools), list(add_dirs), max_turns)
        p = subprocess.Popen(argv, cwd=cwd, env=clean_env(api_key), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as e:
        return BridgeResult(False, None, "spawn", str(e), time.monotonic() - t0, "")

    box: dict = {}
    th = threading.Thread(target=lambda: box.update(out=p.communicate(prompt.encode("utf-8"))), daemon=True)
    th.start()
    while th.is_alive():
        th.join(0.2)
        if cancel is not None and cancel.is_set() or time.monotonic() - t0 > timeout_s:
            _kill_tree(p)
            th.join(5)
            kind = "cancelled" if cancel is not None and cancel.is_set() else "timeout"
            return BridgeResult(False, None, kind, kind, time.monotonic() - t0, "")
    secs = time.monotonic() - t0
    out, err = (b.decode("utf-8", "replace") for b in box.get("out", (b"", b"")))
    try:
        env = json.loads(out)
    except json.JSONDecodeError:
        msg = (err or out).strip()[-500:]
        kind = _classify(msg)
        if kind == "rate_limit":
            msg = _rate_limit_detail(msg)
        return BridgeResult(False, None, kind, msg or f"mã thoát {p.returncode}", secs, out)
    if env.get("is_error") or env.get("subtype") != "success":
        msg = str(env.get("result") or env.get("subtype"))
        kind = "cli" if env.get("subtype") == "error_max_turns" else _classify(msg)
        if kind == "rate_limit":
            msg = _rate_limit_detail(msg)
        return BridgeResult(False, None, kind, msg, secs, out)
    data = env.get("structured_output")
    if not isinstance(data, dict):
        return BridgeResult(False, None, "schema", "không có structured_output", secs, out)
    return BridgeResult(True, data, "ok", None, secs, out)
