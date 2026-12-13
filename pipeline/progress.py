"""Ghi ảnh chụp tiến độ pipeline ra file JSON (cờ --progress). Không bao giờ ném lỗi."""
import json
import os
import tempfile
import time
from datetime import datetime
from pathlib import Path


class Progress:
    """Progress(None) là no-op. Mỗi lần update ghi lại TOÀN BỘ ảnh chụp (không nối log)."""

    def __init__(self, path):
        self.path = Path(path) if path else None
        self._snap = {}
        self._t0 = None

    def update(self, **fields):
        if self.path is None:
            return None
        try:
            now = time.time()
            if self._t0 is None:
                self._t0 = now
                self._snap = {"v": 1, "pid": os.getpid(),
                              "started": datetime.now().isoformat(timespec="seconds"),
                              "stage": None, "step": None, "total": None, "shot": None,
                              "type": None, "message": None, "error": None}
            self._snap.update(fields)
            self._snap["updated"] = datetime.now().isoformat(timespec="seconds")
            self._snap["elapsed"] = round(now - self._t0, 1)
            parent = self.path.parent
            parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=parent, prefix=self.path.name + ".", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    json.dump(self._snap, f, ensure_ascii=False)
                os.replace(tmp, self.path)
            except BaseException:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
                raise
        except Exception:
            pass
        return None

    def done(self):
        self.update(stage="done", message="xong")

    def fail(self, msg):
        self.update(stage="error", error=str(msg)[-2000:], message="Lỗi khi chạy pipeline")
