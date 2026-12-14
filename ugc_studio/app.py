"""Mở cửa sổ UGC Studio: python -m ugc_studio.app"""
import logging
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import paths
from ._version import __version__

log = logging.getLogger("ugc_studio.app")
UI = paths.RES_ROOT / "ui" / "index.html"


def setup_logging() -> None:
    paths.LOGS.mkdir(parents=True, exist_ok=True)
    h = RotatingFileHandler(paths.LOGS / "app.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)


def export_pipeline_env() -> None:
    """Script trong pipeline/ đôi khi được import ngay trong app (assets.poses ở bước Hướng kể). cfg.data_root()
    chỉ đọc UGC_DATA_ROOT; thiếu thì đoán theo chỗ đặt file, mà ở exe đó là thư mục giải nén tạm. Đặt cho chính
    tiến trình app (tiến trình con vẫn nhận qua render.pipeline_env)."""
    import os
    os.environ["UGC_DATA_ROOT"] = str(paths.DATA_ROOT)


def main() -> None:
    import webview
    from .api import Api

    if not paths.APP_ROOT_FOUND:
        import ctypes   # UGC_APP_ROOT sai (exe ngoài repo chạy kiểu standalone nên không rơi vào đây): báo rồi thoát thay vì chạy sai chỗ
        ctypes.windll.user32.MessageBoxW(
            None, "UGC_APP_ROOT đang trỏ tới một thư mục không phải ugc-studio.\n"
                  "Hãy xóa biến môi trường UGC_APP_ROOT hoặc sửa lại cho đúng, rồi mở lại app.",
            "UGC Studio", 0x10)
        return
    setup_logging()
    export_pipeline_env()
    log.info("khởi động %s (exe=%s) APP_ROOT=%s", __version__, paths.FROZEN, paths.APP_ROOT)
    try:
        from . import defaults
        added = defaults.seed()
        if added:
            log.info("chép dữ liệu mặc định vào %s: %s", paths.DATA_ROOT, ", ".join(added))
    except Exception:
        log.exception("không chép được dữ liệu mặc định")
    if paths.FROZEN:
        import sys
        import threading
        from . import updater

        def _cleanup():   # bản cũ có thể còn chạy vài giây sau khi mở bản mới
            for _ in range(30):
                updater.cleanup_old(sys.executable)
                if not Path(sys.executable + ".old").exists():
                    return
                time.sleep(1)
        threading.Thread(target=_cleanup, daemon=True).start()
    api = Api()
    window = webview.create_window("UGC Studio", str(UI), js_api=api, width=1280, height=800,
                                   min_size=(1280, 720))
    window.events.shown += lambda: log.info("window shown")

    def _on_closing():
        try:
            if not api.has_active_render().get("active"):
                return True
            ok = window.create_confirmation_dialog(
                "Đang render",
                "Render (hoặc tạo keyframe) vẫn đang chạy. Đóng app sẽ hủy (phần đã xong được giữ lại). Đóng?")
            if not ok:
                return False
        except Exception:
            log.exception("lỗi khi hỏi đóng cửa sổ — hủy việc đang chạy rồi đóng")
        api.cancel_all_renders()
        # chờ luồng theo dõi kịp taskkill cây tiến trình, kẻo app thoát để lại run_video.py mồ côi
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and api.has_active_render().get("active"):
            time.sleep(0.2)
        return True

    window.events.closing += _on_closing
    webview.start()
    log.info("đã đóng")


if __name__ == "__main__":
    main()
