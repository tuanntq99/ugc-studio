"""Chạy việc nền (gọi Claude...) trong luồng riêng; một việc một lúc, xếp hàng FIFO."""
import logging
import queue
import threading
import time
import uuid
from typing import Any, Callable

from .claude_bridge import MESSAGES, BridgeError

log = logging.getLogger(__name__)
INTERNAL_MSG = "Có lỗi không mong muốn. Xem chi tiết trong nhật ký."


class JobError(Exception):
    """Lỗi có lời nhắn đã viết sẵn cho người dùng (không phải chuỗi thô); runner giữ nguyên message."""

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind, self.message = kind, message


class _Job:
    def __init__(self, kind: str, fn):
        self.kind, self.fn = kind, fn
        self.cancel = threading.Event()
        self.state = "running"
        self.step = "Đang chờ"
        self.t0 = time.monotonic()
        self.t1: float | None = None
        self.result: Any = None
        self.error: dict | None = None


class JobRunner:
    def __init__(self):
        self._jobs: dict[str, _Job] = {}
        self._q: "queue.Queue[tuple[str, _Job]]" = queue.Queue()
        self._lock = threading.Lock()
        self._worker: threading.Thread | None = None

    def start(self, kind: str, fn: Callable[[threading.Event, Callable[[str], None]], Any]) -> str:
        jid = uuid.uuid4().hex[:8]
        job = _Job(kind, fn)
        with self._lock:
            self._jobs[jid] = job
            self._q.put((jid, job))
            if self._worker is None or not self._worker.is_alive():
                self._worker = threading.Thread(target=self._loop, daemon=True, name="jobs")
                self._worker.start()
        return jid

    def _loop(self):
        while True:
            try:
                jid, job = self._q.get(timeout=1)
            except queue.Empty:
                with self._lock:
                    if self._q.empty():
                        self._worker = None
                        return
                continue
            self._run(job)

    def _run(self, job: _Job):
        def progress(step: str):
            job.step = step

        if job.cancel.is_set():
            return self._finish(job, "cancelled", error=_err("cancelled"))
        job.step = "Đang chạy"
        try:
            res = job.fn(job.cancel, progress)
        except BridgeError as e:
            kind = e.kind
            if kind == "cancelled" or job.cancel.is_set():
                return self._finish(job, "cancelled", error=_err("cancelled"))
            log.warning("job %s lỗi bridge: %s%s", job.kind, kind, f" | {(e.detail or '')[:500]}" if e.detail else "")
            return self._finish(job, "error", error=_err(kind))
        except JobError as e:
            if e.kind == "cancelled" or job.cancel.is_set():
                return self._finish(job, "cancelled", error=_err("cancelled"))
            log.warning("job %s lỗi: %s", job.kind, e.kind)
            return self._finish(job, "error", error={"kind": e.kind, "message": e.message})
        except Exception:
            log.exception("job %s lỗi", job.kind)
            return self._finish(job, "error", error={"kind": "internal", "message": INTERNAL_MSG})
        if job.cancel.is_set():
            return self._finish(job, "cancelled", error=_err("cancelled"))
        self._finish(job, "done", result=res)

    def _finish(self, job: _Job, state: str, result=None, error=None):
        job.result, job.error = result, error
        job.t1 = time.monotonic()
        job.state = state

    def status(self, job_id: str) -> dict:
        job = self._jobs.get(job_id)
        if job is None:
            return {"state": "error", "step": "", "elapsed_s": 0.0,
                    "error": {"kind": "unknown_job", "message": "Không tìm thấy tác vụ."}}
        out = {"state": job.state, "step": job.step,
               "elapsed_s": round((job.t1 or time.monotonic()) - job.t0, 2)}
        if job.state == "done":
            out["result"] = job.result
        elif job.error:
            out["error"] = job.error
        return out

    def cancel(self, job_id: str) -> None:
        job = self._jobs.get(job_id)
        if job is not None:
            job.cancel.set()


def _err(kind: str) -> dict:
    return {"kind": kind, "message": MESSAGES.get(kind, kind)}
