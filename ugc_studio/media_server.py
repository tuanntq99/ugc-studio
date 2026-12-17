"""HTTP Range Media Server nội bộ (127.0.0.1) để WebView2 phát trực tiếp .mp4/.wav/.ogg/ảnh trong app."""
from __future__ import annotations

import mimetypes
import re
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

ALLOWED_EXTS = {".mp4", ".webm", ".wav", ".mp3", ".ogg", ".m4a", ".png", ".jpg", ".jpeg"}
MIME_MAP = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """-> (start, end inclusive) hợp lệ hoặc None nếu lỗi/không có Range."""
    if not header or size <= 0:
        return None
    m = _RANGE_RE.match(header.strip())
    if not m:
        return None
    a, b = m.group(1), m.group(2)
    if not a and not b:
        return None
    if not a:
        suffix = int(b)
        if suffix <= 0:
            return None
        start = max(0, size - suffix)
        end = size - 1
    else:
        start = int(a)
        end = int(b) if b else size - 1
    if start >= size or end < start:
        return (-1, -1)
    return start, min(end, size - 1)


class MediaServer:
    """Server HTTP/1.1 nền phục vụ media theo token phiên + Range 206, chỉ nghe 127.0.0.1."""

    def __init__(self, root_getter):
        self._root_getter = root_getter
        self.token = secrets.token_urlsafe(18)
        self._lock = threading.Lock()
        self._srv: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    def ensure_started(self) -> int:
        with self._lock:
            if self._srv is not None:
                return int(self._srv.server_address[1])
            outer = self

            class _Handler(BaseHTTPRequestHandler):
                protocol_version = "HTTP/1.1"

                def log_message(self, format, *args):  # noqa: A002
                    return

                def _serve(self, head_only: bool) -> None:
                    parsed = urlparse(self.path)
                    prefix = f"/media/{outer.token}/"
                    if not parsed.path.startswith(prefix):
                        self.send_error(403)
                        return
                    rel = unquote(parsed.path[len(prefix):]).lstrip("/")
                    if not rel or "\\" in rel or ".." in rel.split("/"):
                        self.send_error(403)
                        return
                    root = Path(outer._root_getter()).resolve()
                    try:
                        target = (root / rel).resolve()
                        target.relative_to(root)
                    except (OSError, ValueError):
                        self.send_error(403)
                        return
                    if target.suffix.lower() not in ALLOWED_EXTS:
                        self.send_error(403)
                        return
                    if not target.is_file():
                        self.send_error(404)
                        return

                    size = target.stat().st_size
                    mime = MIME_MAP.get(target.suffix.lower()) or mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                    rng = parse_range(self.headers.get("Range"), size)
                    if rng == (-1, -1):
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return

                    if rng is not None:
                        start, end = rng
                        length = end - start + 1
                        self.send_response(206)
                        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    else:
                        start, length = 0, size
                        self.send_response(200)

                    self.send_header("Content-Type", mime)
                    self.send_header("Content-Length", str(length))
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    if head_only:
                        return
                    with target.open("rb") as f:
                        f.seek(start)
                        left = length
                        while left > 0:
                            chunk = f.read(min(65536, left))
                            if not chunk:
                                break
                            try:
                                self.wfile.write(chunk)
                            except (BrokenPipeError, ConnectionResetError, OSError):
                                break
                            left -= len(chunk)

                def do_GET(self):
                    self._serve(head_only=False)

                def do_HEAD(self):
                    self._serve(head_only=True)

            self._srv = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
            self._srv.daemon_threads = True
            self._thread = threading.Thread(target=self._srv.serve_forever, daemon=True)
            self._thread.start()
            return int(self._srv.server_address[1])

    def url_for(self, rel: str | Path) -> str | None:
        root = Path(self._root_getter()).resolve()
        p = Path(rel)
        target = p.resolve() if p.is_absolute() else (root / p).resolve()
        try:
            clean_rel = target.relative_to(root).as_posix()
        except ValueError:
            return None
        if not target.is_file() or target.suffix.lower() not in ALLOWED_EXTS:
            return None
        port = self.ensure_started()
        ver = target.stat().st_mtime_ns
        return f"http://127.0.0.1:{port}/media/{self.token}/{clean_rel}?v={ver}"

    def stop(self) -> None:
        with self._lock:
            if self._srv is not None:
                try:
                    self._srv.shutdown()
                    self._srv.server_close()
                except Exception:
                    pass
                self._srv = None
                self._thread = None

