"""Hàm Python mở cho giao diện (pywebview js_api). Mọi hàm trả dict JSON được, không ném lỗi ra UI.

Đường dẫn trả cho UI: tương đối so với DATA_ROOT (posix), hoặc tương đối so với APP_TMP với ảnh tạm
(khóa "tmp"). Không bao giờ trả đường dẫn tuyệt đối của máy.
"""
import atexit
import base64
import binascii
import copy
import dataclasses
import functools
import hashlib
import io
import json
import logging
import os
import re
import shutil
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

from PIL import Image

from . import doctor as doctor_mod
from . import comfy, hw, intake, keystore, paths, policy, render, schemas, script, sku_images, store, voices
from . import actions as actions_mod
from . import broll as broll_mod
from . import chars as chars_mod
from . import hooks as hooks_mod
from . import models as models_mod
from . import patterns as patterns_mod
from . import install_cfg, pattern_ingest, setup_detect, setup_runner, storage, updater, video_ingest
from .media_server import MediaServer
from .claude_bridge import MESSAGES, BridgeError, BridgeResult, redact, run_json
from .validate import check_shots
from .jobs import JobError, JobRunner

log = logging.getLogger(__name__)
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SKU_KEY = re.compile(r"^[a-z0-9]+(?:[-_][a-z0-9]+)*$")
THEMES = ("Sáng", "Tối")
DEFAULTS = {"theme": "Sáng", "last_char": None, "last_location": None, "claude_timeout_s": 300,
            "model_dir": None, "export_dir": None,
            "comfy_free_min": comfy.FREE_MIN, "comfy_kill_min": comfy.KILL_MIN, "claude_mode": "cli"}
CLAUDE_MODES = ("cli", "api_key")
KEY_CACHE_S = 600   # kết quả kiểm key đúng giữ 10 phút (spec Đợt 5 §3.4)
_verify_cache: dict[str, tuple[float, str]] = {}
PURGE_DAYS = 7
PREVIEW_SIDE = 1600
SETUP_TEST_MARK = ".ugc_setup_test"
INTERNAL_MSG = "Có lỗi không mong muốn. Xem chi tiết trong nhật ký."


class ApiError(Exception):
    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind, self.message = kind, message


def _fail(kind: str, message: str) -> dict:
    return {"error": {"kind": kind, "message": message}}


def _safe(fn):
    @functools.wraps(fn)
    def wrapper(self, *a, **k):
        try:
            return fn(self, *a, **k)
        except ApiError as e:
            return _fail(e.kind, e.message)
        except BridgeError as e:
            return _fail(e.kind, MESSAGES.get(e.kind, e.message))
        except JobError as e:
            return _fail(e.kind, e.message)
        except Exception:
            log.exception("api.%s lỗi", fn.__name__)
            return _fail("internal", INTERNAL_MSG)
    return wrapper


def _slug(value, what: str = "sản phẩm") -> str:
    if not isinstance(value, str) or not SLUG.match(value):
        raise ApiError("invalid", f"Tên {what} không hợp lệ")
    return value


def _key(value, what: str = "nhân vật") -> str:
    if not isinstance(value, str) or not SKU_KEY.match(value):
        raise ApiError("invalid", f"Tên {what} không hợp lệ")
    return value


def _rel(p: Path, base: Path) -> str:
    return Path(p).resolve().relative_to(base.resolve()).as_posix()


def settings_path() -> Path:
    return paths.APP_ROOT / "settings.json"


def purge_tmp(max_age_days: int = PURGE_DAYS) -> list[str]:
    """Xóa thư mục con của APP_TMP cũ hơn max_age_days, trừ APP_TMP/bridge."""
    tmp = paths.APP_TMP
    removed = []
    if not tmp.is_dir():
        return removed
    cutoff = time.time() - max_age_days * 86400
    for d in tmp.iterdir():
        try:
            if d.is_dir() and d.name not in ("bridge", "claude-apikey") and d.stat().st_mtime < cutoff:
                shutil.rmtree(d, ignore_errors=True)
                removed.append(d.name)
        except OSError:
            log.warning("không xóa được thư mục tạm %s", d.name)
    return removed


def _err_kind(error: str | None) -> str:
    """StoryboardResult.error = "<kind>: <raw>" -> kind đã biết; không thì "cli"."""
    k = (error or "").split(":")[0].strip()
    return k if k in MESSAGES else "cli"


def _bridge_result(r):
    """Bridge không ok -> BridgeError(kind, detail); chi tiết thô chỉ vào log (đã che key)."""
    if not r.ok:
        log.warning("claude lỗi kind=%s detail=%s", r.kind, redact((r.error or "")[:500]))
        raise BridgeError(r.kind, detail=r.error)
    return r.data


def _key_hash(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def _verify_fresh(key: str) -> str:
    """Kiểm thật (Kiểm máy, lưu key); kết quả đúng vào cache, sai thì bỏ cache."""
    r = keystore.verify(key)
    if r in ("ok", "rate_limit"):
        _verify_cache[_key_hash(key)] = (time.monotonic(), r)
    else:
        _verify_cache.pop(_key_hash(key), None)
    return r


def _verified(key: str) -> str:
    """Trước mỗi lần gọi Claude: dùng cache 10 phút nếu có; chỉ cache kết quả đúng (ok/rate_limit)."""
    hit = _verify_cache.get(_key_hash(key))
    if hit and time.monotonic() - hit[0] < KEY_CACHE_S:
        return hit[1]
    return _verify_fresh(key)


def _reset_cli_config() -> None:
    """Xóa config riêng của CLI (có thể giữ một đoạn key trong .claude.json) khi đổi hoặc xóa key."""
    shutil.rmtree(paths.APP_TMP / "claude-apikey", ignore_errors=True)


class Api:
    def __init__(self, runner: JobRunner | None = None, setup: "setup_runner.SetupRunner | None" = None):
        self.jobs = runner or JobRunner()
        self._setup = setup             # hàng đợi cài: tạo lười ở lần dùng đầu (_setup_q); test tiêm bản giả
        self._setup_probe: dict = {}    # kết quả dò gần nhất (setup_probe) cho setup_start
        self.draft: dict = {}          # trạng thái phiên; job lỗi không xóa
        self._picked: dict[str, Path] = {}
        self._picked_dirs: dict[str, Path] = {}
        self._paste_dir: Path | None = None
        self._job_dirs: list[Path] = []
        self._session_jobs: list[str] = []
        self._policy_jobs: dict[str, str] = {}
        self._policy_lock = threading.RLock()   # policy.json: tick (luồng UI) và job kiểm ghi cùng file
        self._downloads: dict[str, dict] = {}   # model id -> {job, done, total, bps}
        self._dl_lock = threading.Lock()
        self._audio_picked: dict[str, Path] = {}   # token -> file âm thanh / bản đồng ý người dùng chọn
        self._trial_job: str | None = None
        self._voice_jobs: list[str] = []        # việc giọng (thêm mẫu, đọc thử) để render biết mà chờ
        self._voice_lock = threading.Lock()
        self._voice_writing = False             # đang Khóa (voice_ref.py --apply ghi char.json)
        self._media_srv = MediaServer(lambda: paths.DATA_ROOT)
        atexit.register(self._media_srv.stop)
        purge_tmp()

    def _bgm_list(self) -> list[dict]:
        if str(paths.SCRIPTS) not in sys.path:
            sys.path.insert(0, str(paths.SCRIPTS))
        import bgm
        return bgm.list_bgm(paths.DATA_ROOT)

    def _encoder_label(self) -> str:
        if str(paths.SCRIPTS) not in sys.path:
            sys.path.insert(0, str(paths.SCRIPTS))
        import video_enc
        return video_enc.encoder_label("auto")

    @_safe
    def media_url(self, rel):
        """URL HTTP 127.0.0.1 phát trực tiếp media nằm trong DATA_ROOT (hỗ trợ Range 206 cho WebView2)."""
        p = self._data_file(rel)
        return {"url": self._media_srv.url_for(p)}

    # ---- helpers ----
    def _timeout(self) -> int:
        return int(self._read_settings()["claude_timeout_s"])

    def _claude_key(self) -> tuple[str | None, str | None]:
        """(key, lỗi). Chế độ cli → (None, None). Chế độ api_key: thiếu/sai key → bad_key, mất mạng → network."""
        if self._read_settings().get("claude_mode") != "api_key":
            return None, None
        key = keystore.load()
        if not key:
            return None, "bad_key"
        v = _verified(key)
        if v == "invalid":
            return None, "bad_key"
        if v == "network":
            return None, "network"
        return key, None

    def _bridge(self, cancel):
        timeout = self._timeout()

        def call(*a, **k):
            key, err = self._claude_key()
            if err:   # báo ngay, không chờ CLI thử lại ~3 phút (spike part6)
                return BridgeResult(False, None, err, MESSAGES[err], 0.0, "")
            if key:
                k["api_key"] = key
            k.setdefault("timeout_s", timeout)
            return run_json(*a, cancel=cancel, **k)
        return call

    def _start(self, kind, run) -> str:
        jid = self.jobs.start(kind, run)
        self._session_jobs.append(jid)
        return jid

    def _tmp(self, rel: str) -> Path:
        p = (paths.APP_TMP / str(rel)).resolve()
        try:
            p.relative_to(paths.APP_TMP.resolve())
        except ValueError:
            raise ApiError("invalid", "Đường dẫn ảnh không hợp lệ")
        if not p.is_file():
            raise ApiError("invalid", "Không tìm thấy ảnh")
        return p

    def _new_job_dir(self) -> Path:
        d = paths.APP_TMP / uuid.uuid4().hex[:8]
        d.mkdir(parents=True, exist_ok=True)
        self._job_dirs.append(d)
        return d

    def _product_facts(self, pid: str) -> list[str]:
        p = paths.DATA_ROOT / "products" / pid / "product.json"
        return list(json.loads(p.read_text(encoding="utf-8"))["facts"]["items"])

    def _product(self, pid: str) -> dict:
        p = paths.DATA_ROOT / "products" / pid / "product.json"
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ApiError("state", "Không đọc được hồ sơ sản phẩm")
        if not isinstance(d, dict):
            raise ApiError("state", "Hồ sơ sản phẩm không hợp lệ")
        return d

    @staticmethod
    def _product_poses() -> set[str] | None:
        """Tư thế có cờ product trong actions/poses.json; không đọc được thì None (S5 coi mọi library là có sản phẩm)."""
        meta = render._pose_meta()
        if not meta:
            return None
        return {n for n, m in meta.items() if isinstance(m, dict) and m.get("product", True)}

    @staticmethod
    def _policy_script_issues(items: list[dict]) -> list[dict]:
        # S4 ở ③ tính trên thời lượng dự kiến (video thật thường dài hơn vì giọng đọc) → chỉ cảnh báo; ⑤ kiểm bằng timeline thật
        return [{"shot": i.get("shot"), "level": "warn" if i["code"] == "S4" else i["level"],
                 "code": f"policy_{i['code']}", "msg": i["msg"], "hint": i.get("hint")}
                for i in items if i["level"] in ("error", "warn")]

    # ---- hệ thống ----
    @_safe
    def doctor(self):
        mode = self._read_settings().get("claude_mode")
        api_key = keystore.load() if mode == "api_key" else None
        checks = doctor_mod.run_checks(mode=mode if mode in CLAUDE_MODES else "cli", api_key=api_key, verify=_verify_fresh)
        return {"checks": [dataclasses.asdict(c) for c in checks]}

    @_safe
    def list_products(self):
        out = []
        for f in sorted((paths.DATA_ROOT / "products").glob("*/product.json")):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            thumb = None
            skus = d.get("skus") or {}
            first = next(iter(skus.values()), None) if isinstance(skus, dict) else None
            if isinstance(first, dict):
                for k in ("compose_ref", "ref"):
                    rel = first.get(k)
                    if rel and (paths.DATA_ROOT / rel).is_file():
                        thumb = rel
                        break
            out.append({"id": f.parent.name, "name": d.get("name", f.parent.name), "category": d.get("category"),
                        "can_stand": bool(d.get("can_stand", True)), "thumb": thumb,
                        "path": _rel(f, paths.DATA_ROOT)})
        return {"products": out}

    @_safe
    def get_product(self, pid):
        pid = _slug(pid)
        d = self._product(pid)
        base = paths.DATA_ROOT / "products" / pid
        sku_meta = {}
        for sku, info in (d.get("skus") or {}).items():
            info = info or {}
            raw_p = base / "refs" / "_raw" / f"{sku}.png"
            ref_rel = info.get("ref")
            comp_rel = info.get("compose_ref")
            sku_meta[sku] = {
                "has_raw": raw_p.is_file(),
                "ref_exists": bool(ref_rel and (paths.DATA_ROOT / ref_rel).is_file()),
                "compose_exists": bool(comp_rel and (paths.DATA_ROOT / comp_rel).is_file()),
                "bg_cleaned": bool(info.get("bg_cleaned", False)),
            }
        br = []
        for item in broll_mod.list_broll(d, paths.DATA_ROOT):
            br.append({**item, "url": self._media_srv.url_for(item["video"]) if item.get("exists") else None})
        return {"id": pid, "product": d, "sku_meta": sku_meta, "broll_list": br}

    @_safe
    def update_product(self, pid, patch):
        pid = _slug(pid)
        if not isinstance(patch, dict):
            raise ApiError("invalid", "Dữ liệu sản phẩm không hợp lệ")
        d = self._product(pid)
        if "name" in patch:
            name = str(patch["name"] or "").strip()
            if not name:
                raise ApiError("invalid", "Tên sản phẩm không được để trống")
            d["name"] = name
        if "category" in patch:
            d["category"] = str(patch["category"] or "").strip()
        if "look" in patch:
            d["look"] = str(patch["look"] or "").strip()
        if "can_stand" in patch:
            d["can_stand"] = bool(patch["can_stand"])
        if "facts" in patch:
            f_val = patch["facts"].get("items", []) if isinstance(patch["facts"], dict) else patch["facts"]
            if not isinstance(f_val, list):
                raise ApiError("invalid", "Danh sách facts không hợp lệ")
            d.setdefault("facts", {"source": "", "items": []})["items"] = [str(x).strip() for x in f_val if str(x).strip()]
        if "banned_phrases" in patch:
            if not isinstance(patch["banned_phrases"], list):
                raise ApiError("invalid", "Danh sách cụm cấm không hợp lệ")
            d["banned_phrases"] = [str(x).strip() for x in patch["banned_phrases"] if str(x).strip()]
        if "promo" in patch:
            p_val = patch["promo"].get("items", []) if isinstance(patch["promo"], dict) else patch["promo"]
            if not isinstance(p_val, list):
                raise ApiError("invalid", "Danh sách khuyến mãi không hợp lệ")
            d.setdefault("promo", {"verify": True, "note": "", "items": []})["items"] = [str(x).strip() for x in p_val if str(x).strip()]
        if "rules" in patch:
            if not isinstance(patch["rules"], list):
                raise ApiError("invalid", "Danh sách quy tắc không hợp lệ")
            d["rules"] = [str(x).strip() for x in patch["rules"] if str(x).strip()]
        if "disclaimer" in patch:
            disc = str(patch["disclaimer"] or "").strip()
            if disc:
                d["disclaimer"] = disc
            else:
                d.pop("disclaimer", None)
        if "skus" in patch and isinstance(patch["skus"], dict):
            cur_skus = d.get("skus") or {}
            for sku, spatch in patch["skus"].items():
                if sku in cur_skus and isinstance(spatch, dict):
                    for k in ("noun", "brand_ocr", "detect", "look"):
                        if k in spatch:
                            cur_skus[sku][k] = str(spatch[k] or "").strip()
        p = store.save_product(pid, d, overwrite=True)
        return {"ok": True, "product": d, "path": _rel(p, paths.DATA_ROOT)}

    def _video_thumb(self, d: dict) -> str | None:
        """Ảnh đại diện tương đối DATA_ROOT cho thẻ video (keyframe đầu tiên nếu có, không thì ảnh sản phẩm)."""
        pid, cid, loc = d.get("product"), d.get("char"), d.get("location")
        if isinstance(cid, str) and SKU_KEY.match(cid) and isinstance(loc, str) and SKU_KEY.match(loc):
            for s in d.get("shots") or []:
                kf = s.get("keyframe") if isinstance(s, dict) else None
                if not isinstance(kf, str) or not SKU_KEY.match(kf):
                    continue
                cand = (
                    paths.DATA_ROOT / "chars" / cid / "keyframes" / loc / "free.png"
                    if kf == "free"
                    else (paths.DATA_ROOT / "chars" / cid / "keyframes" / loc / str(pid) / f"{kf}.png" if pid else None)
                )
                if cand and cand.is_file():
                    return _rel(cand, paths.DATA_ROOT)
        if isinstance(pid, str) and SLUG.match(pid):
            try:
                prod = self._product(pid)
                first = next(iter((prod.get("skus") or {}).values()), None)
                if isinstance(first, dict):
                    for k in ("compose_ref", "ref"):
                        rel = first.get(k)
                        if rel and (paths.DATA_ROOT / rel).is_file():
                            return Path(rel).as_posix()
            except ApiError:
                pass
        return None

    @_safe
    def list_videos(self):
        out = []
        for f in sorted((paths.DATA_ROOT / "videos").glob("*/shots.json")):
            if f.parent.name.startswith("_"):      # thư mục nội bộ (vd _setup_test còn sót), không hiện cho người dùng
                continue
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            out.append({"id": f.parent.name, "name": d.get("product"), "product": d.get("product"), "char": d.get("char"),
                        "location": d.get("location"), "path": _rel(f, paths.DATA_ROOT),
                        "pattern_id": d.get("pattern_id"),
                        "thumb": self._video_thumb(d),
                        "policy": self._policy_label(f.parent), "platforms": policy.load_platforms(f.parent)})
        return {"videos": out}

    def _read_settings(self) -> dict:
        s = dict(DEFAULTS)
        try:
            data = json.loads(settings_path().read_text(encoding="utf-8"))
            if isinstance(data, dict):
                s.update({k: data[k] for k in DEFAULTS if k in data})
        except (OSError, ValueError):
            pass
        return s

    @_safe
    def get_settings(self):
        return self._read_settings()

    @_safe
    def set_settings(self, d):
        if not isinstance(d, dict):
            raise ApiError("invalid", "Cài đặt không hợp lệ")
        s = self._read_settings()
        new = {k: d[k] for k in DEFAULTS if k in d}
        if "theme" in new and new["theme"] not in THEMES:
            raise ApiError("invalid", "Giao diện chỉ nhận Sáng hoặc Tối")
        if "claude_mode" in new:
            if new["claude_mode"] not in CLAUDE_MODES:
                raise ApiError("invalid", "Chế độ Claude không hợp lệ")
            if new["claude_mode"] == "api_key" and not keystore.load():
                raise ApiError("invalid", "Nhập và lưu API key trước.")
        if "claude_timeout_s" in new:
            t = new["claude_timeout_s"]
            if isinstance(t, bool) or not isinstance(t, int) or not 10 <= t <= 3600:
                raise ApiError("invalid", "Thời gian chờ Claude phải từ 10 đến 3600 giây")
        for k in ("comfy_free_min", "comfy_kill_min"):
            if k in new and not comfy.minute_ok(new[k]):
                raise ApiError("invalid", "Số phút phải là số nguyên từ 1 đến 240")
        if {"comfy_free_min", "comfy_kill_min"} & new.keys():
            f, k = new.get("comfy_free_min", s["comfy_free_min"]), new.get("comfy_kill_min", s["comfy_kill_min"])
            if not (comfy.minute_ok(f) and comfy.minute_ok(k) and k > f):
                raise ApiError("invalid", "Số phút tự tắt phải lớn hơn số phút tự dỡ model")
        for k in ("last_char", "last_location"):
            if k in new and new[k] is not None and not isinstance(new[k], str):
                raise ApiError("invalid", "Giá trị cài đặt không hợp lệ")
        for k in ("model_dir", "export_dir"):
            if k in new and new[k] is not None:
                v = new[k]
                if not isinstance(v, str) or not v.strip() or len(v) > 240 or not Path(v.strip()).is_absolute():
                    raise ApiError("invalid", "Đường dẫn thư mục không hợp lệ")
                new[k] = v.strip()
        s.update(new)
        store.atomic_write_json(settings_path(), s)
        return s

    # ---- Claude: chế độ đăng nhập (Đợt 5). Không bao giờ trả key cho UI. ----
    def _set_mode(self, mode: str) -> None:
        s = self._read_settings()
        s["claude_mode"] = mode
        store.atomic_write_json(settings_path(), s)

    @_safe
    def claude_auth(self):
        mode = self._read_settings().get("claude_mode")
        key = keystore.load()
        return {"mode": mode if mode in CLAUDE_MODES else "cli", "has_key": bool(key),
                "hint": keystore.hint(key) if key else None}

    @_safe
    def claude_key_set(self, key):
        k = keystore.normalize(key)
        if k is None:
            raise ApiError("invalid", "API key phải bắt đầu bằng sk-ant- và đủ dài.")
        v = keystore.verify(k)
        if v == "invalid":
            raise ApiError("bad_key", "Anthropic từ chối key này. Kiểm tra lại key rồi thử lại.")
        if v == "network":
            raise ApiError("network", "Không kiểm được key vì lỗi mạng. Chưa lưu key.")
        _reset_cli_config()
        keystore.save(k)
        _verify_cache[_key_hash(k)] = (time.monotonic(), v)
        self._set_mode("api_key")
        return {"ok": True, "mode": "api_key", "hint": keystore.hint(k)}

    @_safe
    def claude_key_clear(self):
        keystore.clear()
        _verify_cache.clear()
        _reset_cli_config()
        self._set_mode("cli")
        return {"ok": True, "mode": "cli"}

    # ---- ComfyUI ----
    @_safe
    def comfy_status(self):
        st = comfy.status()
        f, k = comfy.minutes()
        if st.get("state") != "off" and not st.get("watcher"):   # ComfyUI bật ngoài app: gắn watcher
            try:
                comfy.ensure_watcher(f, k)
            except Exception as e:
                log.warning("không bật được watcher ComfyUI: %s", e)
        return {**st, "free_min": f, "kill_min": k, "render_active": render.RUNNER.active()}

    @_safe
    def comfy_free(self):
        comfy.free()
        return {"ok": True}

    @_safe
    def comfy_stop(self):
        try:
            return {"stopped": comfy.stop(render_active=render.RUNNER.active())}
        except comfy.ComfyBusy:
            raise ApiError("busy", "ComfyUI đang làm việc, chưa tắt được.")

    # ---- máy / model ----
    def _model_dir(self) -> Path:
        v = self._read_settings().get("model_dir")
        return Path(v) if isinstance(v, str) and v else models_mod.default_model_dir()

    @_safe
    def machine_info(self):
        info = hw.probe()
        return {"info": info, "grade": hw.grade(info),
                "standard": {k: dict(v) for k, v in hw.STANDARD.items()}}

    @_safe
    def suggest_dirs(self):
        return hw.suggest_dirs(hw.probe(), models_mod.default_model_dir())

    @_safe
    def pick_folder(self):
        import webview
        if not webview.windows:
            return {"path": None}
        kind = getattr(getattr(webview, "FileDialog", None), "FOLDER", None) or webview.FOLDER_DIALOG
        sel = webview.windows[0].create_file_dialog(kind)
        return {"path": str(sel[0]) if sel else None}

    @_safe
    def models_list(self):
        with self._dl_lock:
            for k in [k for k, v in self._downloads.items()
                      if v.get("job") and self.jobs.status(v["job"])["state"] != "running"]:
                del self._downloads[k]   # job bị hủy trước khi chạy thì không có finally dọn
            dl = {k: dict(v) for k, v in self._downloads.items()}
        return models_mod.scan(self._model_dir(), hw.probe(), dl)

    @_safe
    def model_download(self, mid):
        if not isinstance(mid, str):
            raise ApiError("invalid", "Mã model không hợp lệ")
        m = models_mod._find(mid)   # id lạ / không tải được -> báo lỗi ngay, không tạo job
        if not m.get("manage") or m.get("commercial") is False or m.get("kind") == "cli":
            raise models_mod.ModelError("state", "Model này không tải được.")
        md = self._model_dir()
        with self._dl_lock:
            if mid in self._downloads:
                raise ApiError("state", "Model này đang được tải.")
            st = {"job": None, "done": 0, "total": 0, "bps": 0.0}
            self._downloads[mid] = st

        def run(cancel, progress):
            def on_prog(done, total, bps):
                st.update(done=done, total=total, bps=bps)
                progress(f"Đang tải {done}/{total}")
            try:
                return models_mod.download(mid, md, cancel, on_prog)
            finally:
                with self._dl_lock:
                    self._downloads.pop(mid, None)

        try:
            jid = self.jobs.start("model", run)   # không vào _session_jobs: đổi phiên không hủy tải
        except Exception:
            with self._dl_lock:
                self._downloads.pop(mid, None)
            raise
        st["job"] = jid
        return {"job": jid}

    @_safe
    def model_remove_plan(self, mid):
        if not isinstance(mid, str):
            raise ApiError("invalid", "Mã model không hợp lệ")
        with self._dl_lock:
            if mid in self._downloads:
                raise ApiError("state", "Model đang tải, hủy tải trước khi gỡ.")
        return models_mod.remove_plan(mid, self._model_dir())

    @_safe
    def model_remove(self, mid, token):
        if not isinstance(mid, str):
            raise ApiError("invalid", "Mã model không hợp lệ")
        return models_mod.remove(mid, token)

    # ---- nhập sản phẩm ----
    @_safe
    def pick_images(self, allow_multiple=True):
        """Mở hộp thoại chọn ảnh. Trả {"images": [{"token", "name"}]}; analyze/create_char nhận "token"."""
        import webview
        if not webview.windows:
            return {"images": []}
        sel = webview.windows[0].create_file_dialog(
            webview.OPEN_DIALOG, allow_multiple=bool(allow_multiple),
            file_types=("Ảnh (*.jpg;*.jpeg;*.png;*.webp)",))
        out = []
        for s in sel or []:
            tok = uuid.uuid4().hex[:8]
            self._picked[tok] = Path(s)
            out.append({"token": tok, "name": Path(s).name})
        return {"images": out}

    @_safe
    def add_image(self, name, b64):
        """Ảnh dán/thả (base64, có thể kèm tiền tố data:). Kiểm như validate_images, ghi vào thư mục phiên với tên
        trung tính input_<n>.<ext> (name chỉ để hiện). -> {"token", "name"}; token dùng cho analyze."""
        from . import sku_images
        if len(self._picked) >= sku_images.MAX_FILES:
            raise ApiError("invalid", f"Tối đa {sku_images.MAX_FILES} ảnh")
        if not isinstance(b64, str) or not b64:
            raise ApiError("invalid", "Ảnh dán không hợp lệ")
        if b64.startswith("data:"):
            b64 = b64.partition(",")[2]
        if len(b64) > sku_images.MAX_BYTES * 4 // 3 + 16:
            raise ApiError("invalid", "Ảnh lớn hơn 20 MB")
        try:
            raw = base64.b64decode(b64, validate=True)
        except (binascii.Error, ValueError):
            raise ApiError("invalid", "Ảnh dán không hợp lệ")
        if self._paste_dir is None:
            self._paste_dir = self._new_job_dir()
        tmp = self._paste_dir / f"pending_{uuid.uuid4().hex[:6]}"
        tmp.write_bytes(raw)
        try:
            ok, bad = sku_images.validate_images([tmp])
            if not ok:
                disp = Path(str(name or "ảnh")).name
                reason = bad[0].split(": ", 1)[-1] if bad else "không hợp lệ"
                raise ApiError("invalid", f"{disp}: {reason}")
            with Image.open(tmp) as im:
                ext = sku_images._EXT[im.format]
            dst = self._paste_dir / f"input_{len(self._picked) + 1}_{uuid.uuid4().hex[:4]}.{ext}"
            os.replace(tmp, dst)
        finally:
            tmp.unlink(missing_ok=True)
        tok = uuid.uuid4().hex[:8]
        self._picked[tok] = dst
        return {"token": tok, "name": Path(str(name or "ảnh")).name}

    @_safe
    def stage_picked(self, token):
        """Chép một ảnh đã chọn (token từ pick_images/add_image) sang APP_TMP để cắt lại/xem trước."""
        if token not in self._picked:
            raise ApiError("invalid", "Ảnh chưa được chọn qua hộp thoại")
        ok, bad = sku_images.validate_images([self._picked[token]])
        if not ok:
            raise ApiError("invalid", bad[0] if bad else "Ảnh không hợp lệ")
        staged = sku_images.prepare_inputs(ok)
        self._job_dirs.append(staged[0].parent)
        return {"image": _rel(staged[0], paths.APP_TMP)}

    def _data_file(self, rel: str) -> Path:
        base = paths.DATA_ROOT.resolve()
        try:
            p = (base / str(rel)).resolve()
            p.relative_to(base)
        except (ValueError, OSError):
            raise ApiError("invalid", "Đường dẫn ảnh không hợp lệ")
        if not p.is_file():
            raise ApiError("invalid", "Không tìm thấy ảnh")
        return p

    @_safe
    def image_data(self, rel, root="tmp"):
        """Xem trước ảnh cho UI. root "tmp" (APP_TMP) hoặc "data" (DATA_ROOT). Thu nhỏ cạnh dài <= 1600 px.
        -> {"data_url", "w", "h"} với w,h là kích thước GỐC."""
        if root == "tmp":
            p = self._tmp(rel)
        elif root == "data":
            p = self._data_file(rel)
        else:
            raise ApiError("invalid", "Đường dẫn ảnh không hợp lệ")
        try:
            with Image.open(p) as im:
                w, h = im.size
                alpha = im.mode in ("RGBA", "LA", "P")
                im = im.convert("RGBA" if alpha else "RGB")
                im.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE))
                buf = io.BytesIO()
                if alpha:
                    im.save(buf, "PNG")
                    mime = "image/png"
                else:
                    im.save(buf, "JPEG", quality=85)
                    mime = "image/jpeg"
        except Exception:
            raise ApiError("invalid", "Không mở được ảnh")
        return {"data_url": f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode("ascii"), "w": w, "h": h}

    @_safe
    def analyze(self, images, link="", name="", pasted=""):
        """images: danh sách token từ pick_images. -> {"job"}; kết quả job:
        {"job_dir", "images": [tmp-rel], "warnings", "candidates", "blocked_pages"}."""
        images = list(images or [])
        errs = intake.check_inputs(images, link, name, pasted)
        if errs:
            raise ApiError("invalid", errs[0])
        srcs = []
        for t in images:
            if t not in self._picked:
                raise ApiError("invalid", "Ảnh chưa được chọn qua hộp thoại")
            srcs.append(self._picked[t])
        ok, bad = sku_images.validate_images(srcs)
        if images and not ok:
            raise ApiError("invalid", bad[0] if bad else "Không có ảnh hợp lệ")
        staged = sku_images.prepare_inputs(ok) if ok else []
        job_dir = staged[0].parent if staged else self._new_job_dir()
        if staged:
            self._job_dirs.append(job_dir)
        self.draft = d = {"job_dir": job_dir, "link": link, "name": name}

        def run(cancel, progress):
            progress("Đang nhận diện sản phẩm")
            r = intake.recognize(job_dir, link, name, pasted, bridge=self._bridge(cancel))
            data = _bridge_result(r)
            d["candidates"] = data["candidates"]
            return {"job_dir": _rel(job_dir, paths.APP_TMP), "images": [_rel(p, paths.APP_TMP) for p in staged],
                    "warnings": bad, "candidates": data["candidates"], "blocked_pages": data["blocked_pages"]}
        return {"job": self._start("analyze", run)}

    @_safe
    def choose_candidate(self, index):
        """index: vị trí trong candidates của analyze. Lưu draft["chosen"]; tải ảnh image_url của ứng viên (nếu có).
        -> {"chosen", "images": [tmp-rel ảnh đầu vào + ảnh tải về], "warnings"}."""
        cands = self.draft.get("candidates")
        if cands is None:
            raise ApiError("state", "Chưa nhận diện sản phẩm")
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(cands):
            raise ApiError("invalid", "Lựa chọn không hợp lệ")
        chosen = cands[index]
        self.draft["chosen"] = chosen
        job_dir = self.draft["job_dir"]
        warnings = []
        url = chosen.get("image_url")
        if url:
            _, warnings = intake.fetch_candidate_images([url], job_dir)
        imgs = sorted(p for p in Path(job_dir).iterdir() if p.is_file() and p.suffix.lower() in (".jpg", ".png", ".webp"))
        return {"chosen": chosen, "images": [_rel(p, paths.APP_TMP) for p in imgs], "warnings": warnings}

    @_safe
    def detect(self, image):
        """image: đường dẫn tương đối APP_TMP. -> {"boxes": [{box, score, label, warning?}]}."""
        p = self._tmp(image)
        try:
            boxes = sku_images.detect(p)
        except Exception:
            log.exception("detect lỗi")
            raise ApiError("detect", "Không khoanh được sản phẩm trong ảnh. Hãy thử ảnh khác.")
        for b in boxes:
            w = sku_images.size_warning(b["box"])
            if w:
                b["warning"] = w
        return {"boxes": boxes}

    @_safe
    def save_skus(self, pid, skus, overwrite=False, clean_bg=True):
        """skus: {sku: {"image": tmp-rel, "box": [x0,y0,x1,y1]}}. Ghi products/<pid>/refs/<sku>.raw.png,
        products/<pid>/refs/<sku>.png (đã tách nền nếu clean_bg) và products/<pid>/<sku>_1x1.png (đệm vuông).
        -> {"ok": true, "skus": {sku: {ref, compose_ref}}, "cleaned": {sku: bool}} | {"exists": true, "files": [...]}."""
        pid = _slug(pid)
        if not isinstance(skus, dict) or not skus:
            raise ApiError("invalid", "Chưa có SKU nào")
        base = paths.DATA_ROOT / "products" / pid
        plan = {}
        for sku, d in skus.items():
            if not isinstance(sku, str) or not SKU_KEY.match(sku):
                raise ApiError("invalid", "Tên SKU không hợp lệ")
            plan[sku] = (self._tmp(d["image"]), [int(v) for v in d["box"]])
        clash = [f"products/{pid}/refs/{s}.png" for s in plan if (base / "refs" / f"{s}.png").exists()]
        clash += [f"products/{pid}/{s}_1x1.png" for s in plan if (base / f"{s}_1x1.png").exists()]
        if clash and not overwrite:
            return {"exists": True, "files": clash}
        (base / "refs" / "_raw").mkdir(parents=True, exist_ok=True)
        assets = {}
        cleaned_map = {}
        staged = []
        try:
            self._write_skus(plan, base, assets, staged, clean_bg=bool(clean_bg), cleaned_map=cleaned_map)
        finally:
            for t, _ in staged:
                t.unlink(missing_ok=True)
        self.draft["sku_assets"] = {
            "refs": {},
            "skus": {k: {**v, "bg_cleaned": cleaned_map.get(k, False)} for k, v in assets.items()},
        }
        return {"ok": True, "skus": assets, "cleaned": cleaned_map}

    @staticmethod
    def _write_skus(plan, base, assets, staged, *, clean_bg=True, cleaned_map=None):
        (base / "refs" / "_raw").mkdir(parents=True, exist_ok=True)
        for sku, (img, box) in plan.items():
            raw = base / "refs" / "_raw" / f"{sku}.png"
            ref = base / "refs" / f"{sku}.png"
            comp = base / f"{sku}_1x1.png"
            raw_t = raw.with_name(raw.name + ".tmp")
            ref_t, comp_t = ref.with_name(ref.name + ".tmp"), comp.with_name(comp.name + ".tmp")
            staged.extend([(raw_t, raw), (ref_t, ref), (comp_t, comp)])
            sku_images.crop_sku(img, box, raw_t)
            if clean_bg:
                res = sku_images.clean_background(raw_t, ref_t)
                cleaned = bool(res["cleaned"])
            else:
                shutil.copy2(raw_t, ref_t)
                cleaned = False
            sku_images.pad_square(ref_t, comp_t)
            assets[sku] = {"ref": _rel(ref, paths.DATA_ROOT), "compose_ref": _rel(comp, paths.DATA_ROOT)}
            if cleaned_map is not None:
                cleaned_map[sku] = cleaned
        for t, final in list(staged):
            store.backup(final)          # đã có file thì sao lưu .bak trước khi đè
            os.replace(t, final)

    @_safe
    def toggle_sku_bg(self, pid, sku, clean):
        pid = _slug(pid)
        sku = _key(sku, "SKU")
        base = paths.DATA_ROOT / "products" / pid
        raw = base / "refs" / "_raw" / f"{sku}.png"
        ref = base / "refs" / f"{sku}.png"
        comp = base / f"{sku}_1x1.png"
        pjson = base / "product.json"
        prod = self._product(pid) if pjson.is_file() else None
        if prod is not None and sku not in (prod.get("skus") or {}):
            raise ApiError("invalid", f"Không tìm thấy SKU {sku}")
        if not raw.is_file():
            if ref.is_file():
                (base / "refs" / "_raw").mkdir(parents=True, exist_ok=True)
                shutil.copy2(ref, raw)
            else:
                raise ApiError("state", "Chưa có ảnh gốc của SKU này")
        ref_t, comp_t = ref.with_name(ref.name + ".tmp"), comp.with_name(comp.name + ".tmp")
        try:
            if bool(clean):
                res = sku_images.clean_background(raw, ref_t)
                cleaned = bool(res["cleaned"])
            else:
                shutil.copy2(raw, ref_t)
                cleaned = False
            sku_images.pad_square(ref_t, comp_t)
            store.backup(ref); os.replace(ref_t, ref)
            store.backup(comp); os.replace(comp_t, comp)
        finally:
            ref_t.unlink(missing_ok=True)
            comp_t.unlink(missing_ok=True)
        ref_rel, comp_rel = _rel(ref, paths.DATA_ROOT), _rel(comp, paths.DATA_ROOT)
        if prod is not None:
            prod["skus"][sku]["ref"] = ref_rel
            prod["skus"][sku]["compose_ref"] = comp_rel
            prod["skus"][sku]["bg_cleaned"] = cleaned
            store.save_product(pid, prod, overwrite=True)
        draft_skus = (self.draft.get("sku_assets") or {}).get("skus") or {}
        if sku in draft_skus:
            draft_skus[sku].update(ref=ref_rel, compose_ref=comp_rel, bg_cleaned=cleaned)
        return {"ok": True, "cleaned": cleaned, "ref": ref_rel, "compose_ref": comp_rel}

    @_safe
    def recrop_sku(self, pid, sku, image_rel, box, root="tmp", clean_bg=True):
        pid = _slug(pid)
        sku = _key(sku, "SKU")
        if not isinstance(box, list) or len(box) != 4:
            raise ApiError("invalid", "Khung cắt không hợp lệ")
        coords = [int(v) for v in box]
        if coords[2] <= coords[0] or coords[3] <= coords[1]:
            raise ApiError("invalid", "Kích thước khung cắt không hợp lệ")
        src = self._tmp(image_rel) if root == "tmp" else (self._data_file(image_rel) if root == "data" else None)
        if src is None:
            raise ApiError("invalid", "Nguồn ảnh không hợp lệ")
        d = self._product(pid)
        base = paths.DATA_ROOT / "products" / pid
        (base / "refs" / "_raw").mkdir(parents=True, exist_ok=True)
        assets, cleaned_map, staged = {}, {}, []
        try:
            self._write_skus({sku: (src, coords)}, base, assets, staged, clean_bg=bool(clean_bg), cleaned_map=cleaned_map)
        finally:
            for t, _ in staged:
                t.unlink(missing_ok=True)
        skus = d.setdefault("skus", {})
        cur = skus.get(sku) or {"noun": sku, "detect": sku, "brand_ocr": "", "look": ""}
        cur["ref"] = assets[sku]["ref"]
        cur["compose_ref"] = assets[sku]["compose_ref"]
        cur["bg_cleaned"] = cleaned_map[sku]
        skus[sku] = cur
        store.save_product(pid, d, overwrite=True)
        return {"ok": True, "sku": sku, "cleaned": cleaned_map[sku], **assets[sku]}

    @_safe
    def delete_sku(self, pid, sku):
        pid = _slug(pid)
        sku = _key(sku, "SKU")
        d = self._product(pid)
        skus = d.get("skus") or {}
        if sku not in skus:
            raise ApiError("invalid", f"Không tìm thấy SKU {sku}")
        if len(skus) <= 1:
            raise ApiError("invalid", "Sản phẩm cần ít nhất 1 SKU")
        del skus[sku]
        store.save_product(pid, d, overwrite=True)
        return {"ok": True, "skus": list(skus)}

    @_safe
    def research(self, skus=None):
        """skus: danh sách tên SKU (mặc định lấy từ save_skus). -> {"job"}; kết quả job = hồ sơ nghiên cứu."""
        d = self.draft
        chosen = d.get("chosen")
        if not chosen:
            raise ApiError("state", "Chưa chọn sản phẩm")
        names = list(skus) if skus else list((d.get("sku_assets") or {}).get("skus", {}))
        if not names or not all(isinstance(s, str) and SKU_KEY.match(s) for s in names):
            raise ApiError("invalid", "Chưa có SKU nào")

        def run(cancel, progress):
            progress("Đang nghiên cứu sản phẩm")
            data = _bridge_result(intake.research(chosen, names, bridge=self._bridge(cancel)))
            d["research"] = data
            return data
        return {"job": self._start("research", run)}

    @_safe
    def preview_product(self, pid):
        """Hồ sơ dựng từ nghiên cứu + ảnh SKU của phiên (không ghi đĩa) để UI cho người dùng sửa rồi gửi save_product."""
        pid = _slug(pid)
        if "research" not in self.draft:
            raise ApiError("state", "Chưa có kết quả nghiên cứu")
        return {"product": intake.build_product(pid, self.draft["research"], self.draft.get("sku_assets") or {})}

    @_safe
    def save_product(self, pid, product=None, overwrite=False):
        """product: dict người dùng đã sửa; bỏ trống thì dựng từ draft (research + sku_assets).
        -> {"ok": true, "path"} | {"exists": true}."""
        pid = _slug(pid)
        if product is None:
            if "research" not in self.draft:
                raise ApiError("state", "Chưa có kết quả nghiên cứu")
            product = intake.build_product(pid, self.draft["research"], self.draft.get("sku_assets") or {})
        if not isinstance(product, dict):
            raise ApiError("invalid", "Hồ sơ sản phẩm không hợp lệ")
        try:
            p = store.save_product(pid, product, overwrite=bool(overwrite))
        except store.ExistsError:
            return {"exists": True}
        return {"ok": True, "path": _rel(p, paths.DATA_ROOT)}

    # ---- kịch bản ----
    def _set_ctx(self, pid, char, location, ctx):
        self.draft["ctx"] = ctx
        self.draft["ctx_key"] = (pid, char, location)

    @_safe
    def suggest_angles(self, pid, char, location, pattern_id=None):
        pid, char, location = _slug(pid), _key(char, "nhân vật"), _key(location, "bối cảnh")
        pat = self._load_pattern_opt(pattern_id)
        ctx = script.storyboard_context(pid, char, location)
        self._set_ctx(pid, char, location, ctx)

        def run(cancel, progress):
            progress("Đang đề xuất hướng kể")
            return _bridge_result(script.suggest_angles(ctx, pattern=pat, bridge=self._bridge(cancel)))
        return {"job": self._start("angles", run)}

    @_safe
    def write_storyboard(self, pid, char, location, angle, pattern_id=None):
        pid, char, location = _slug(pid), _key(char, "nhân vật"), _key(location, "bối cảnh")
        if not isinstance(angle, dict):
            raise ApiError("invalid", "Hướng kể không hợp lệ")
        pat = self._load_pattern_opt(pattern_id)
        ctx = script.storyboard_context(pid, char, location)
        d = self.draft
        self._set_ctx(pid, char, location, ctx)

        def run(cancel, progress):
            progress("Đang viết storyboard")
            res = script.write_storyboard(ctx, angle, vid=store.suggest_vid(pid, 22), char_id=char,
                                          location=location, product_id=pid, pattern=pat,
                                          bridge=self._bridge(cancel))
            if res.shots is None:
                kind = _err_kind(res.error)
                log.warning("storyboard lỗi kind=%s detail=%s", kind, redact((res.error or "")[:500]))
                raise BridgeError(kind, detail=res.error)
            total = sum(float(s.get("dur", 0)) for s in res.shots["shots"])
            res.shots["id"] = store.suggest_vid(pid, total)
            d["shots"] = res.shots
            warning = MESSAGES[_err_kind(res.error)] if res.error else None
            return {"shots": res.shots, "vid": res.shots["id"], "attempts": res.attempts,
                    "warning": warning, **script.split_issues(res.issues)}
        return {"job": self._start("storyboard", run)}

    @_safe
    def rewrite_shot(self, pid, shots, shot_id, hint=""):
        pid = _slug(pid)
        if not isinstance(shots, dict) or not any(s.get("id") == shot_id for s in shots.get("shots", [])):
            raise ApiError("invalid", "Không tìm thấy cảnh cần viết lại")
        char = _key(shots.get("char"), "nhân vật")
        location = _key(shots.get("location"), "bối cảnh")
        d = self.draft
        if d.get("ctx_key") == (pid, char, location) and d.get("ctx"):
            ctx = d["ctx"]
        else:
            ctx = script.storyboard_context(pid, char, location)
            self._set_ctx(pid, char, location, ctx)

        def run(cancel, progress):
            progress(f"Đang viết lại cảnh {shot_id}")
            data = _bridge_result(script.rewrite_shot(ctx, shots, shot_id, hint, bridge=self._bridge(cancel)))
            merged = script.replace_shot(shots, shot_id, data)
            d["shots"] = merged
            return {"shots": merged, **self.validate(merged, pid=pid)}
        return {"job": self._start("rewrite", run)}

    @_safe
    def list_chars(self):
        """-> {"chars": [{id, name, locations: [tên bối cảnh]}]} từ DATA_ROOT/chars/<id>/char.json."""
        return {"chars": [
            {"id": c["id"], "name": c["name"], "locations": c["locations"]}
            for c in chars_mod.list_chars()
        ]}

    def _image_token(self, tok, what: str = "ảnh") -> Path:
        p = self._picked.get(tok) if isinstance(tok, str) else None
        if not p or not p.is_file():
            raise ApiError("invalid", f"Chưa chọn {what}")
        return p

    @_safe
    def get_char(self, cid):
        return self._vcall(chars_mod.get_char, cid)

    @_safe
    def create_char(self, cid, data, face_token, loc_id=None, loc_data=None, loc_ref_token=None):
        face_src = self._image_token(face_token, "ảnh gương mặt chính diện")
        loc_src = self._image_token(loc_ref_token, "ảnh bối cảnh") if loc_ref_token else None
        return self._vcall(chars_mod.create_char, cid, data, face_src, loc_id, loc_data, loc_src)

    @_safe
    def update_char(self, cid, patch):
        return self._vcall(chars_mod.update_char, cid, patch)

    @_safe
    def set_char_view(self, cid, view_key, image_token):
        src = self._image_token(image_token, "ảnh hướng nhân vật")
        return self._vcall(chars_mod.set_char_view, cid, view_key, src)

    @_safe
    def delete_char_view(self, cid, view_key):
        return self._vcall(chars_mod.delete_char_view, cid, view_key)

    @_safe
    def set_char_location(self, cid, loc_id, data=None, image_token=None):
        src = self._image_token(image_token, "ảnh bối cảnh") if image_token else None
        return self._vcall(chars_mod.set_char_location, cid, loc_id, data, src)

    @_safe
    def storyboard_options(self, pid, char, location):
        """Giá trị chọn được ở bước ③: loại cảnh, tư thế (kèm đường dẫn keyframe tương đối DATA_ROOT hoặc None),
        hành động, ảnh sản phẩm (ref), giới hạn."""
        pid, char, location = _slug(pid), _key(char, "nhân vật"), _key(location, "bối cảnh")
        ctx = script.storyboard_context(pid, char, location)
        if str(paths.SCRIPTS) not in sys.path:
            sys.path.insert(0, str(paths.SCRIPTS))
        from assets import keyframe_path
        poses = []
        for p in ctx["poses"]:
            kf = keyframe_path(char, location, pid, p["name"]) if p["has_keyframe"] else None
            poses.append({**p, "keyframe": Path(kf).as_posix() if kf else None})
        prod_ctx = ctx.get("product") or {}
        broll_items = []
        try:
            real_prod = self._product(pid)
            for item in broll_mod.list_broll(real_prod, paths.DATA_ROOT):
                broll_items.append({**item, "url": self._media_srv.url_for(item["video"]) if item.get("exists") else None})
        except Exception:
            broll_items = [{"slug": k, "label": k, "exists": True} for k in (prod_ctx.get("broll") or [])]
        skus_list = list(prod_ctx.get("skus") or [])
        act_meta = {a["id"]: a for a in actions_mod.list_actions(char=char, location=location, product=pid)}
        enriched_actions = [
            {
                **a,
                "label": act_meta.get(a["name"], {}).get("label") or a["name"],
                "category": act_meta.get(a["name"], {}).get("category") or "handheld",
                "has_clip": bool(act_meta.get(a["name"], {}).get("has_clip")),
                "clips_count": int(act_meta.get(a["name"], {}).get("clips_count") or 0),
            }
            for a in (ctx.get("actions") or [])
        ]
        return {"types": list(schemas.TYPES), "poses": poses, "actions": enriched_actions,
                "refs": prod_ctx.get("refs") or [], "broll": broll_items, "skus": skus_list,
                "bgm_list": self._bgm_list(), "limits": ctx["limits"], "platforms": policy.platform_options()}

    @_safe
    def validate(self, shots, pid=None, platforms=None):
        """-> {blocking, keyframe, warn, facts}; facts = danh sách facts của sản phẩm dùng để đối chiếu.

        platforms: nền tảng cần kiểm policy (None = mặc định TikTok); [] = không thêm lỗi policy."""
        if not isinstance(shots, dict):
            raise ApiError("invalid", "Storyboard không hợp lệ")
        plats = policy.DEFAULT_PLATFORMS if platforms is None else self._platforms_arg(platforms)
        pid = _slug(pid or shots.get("product"))
        product = self._product(pid)
        facts = list(product["facts"]["items"])
        items = check_shots(shots) + script.facts_warnings(shots, facts)
        items += self._moods_stale_issues(shots)
        if "tiktok" in plats:
            items += self._policy_script_issues(policy.script_items(shots, product, None, self._product_poses()))
        return {**script.split_issues(items), "facts": facts}

    @staticmethod
    def _moods_stale_issues(shots) -> list[dict]:
        """Nhân vật chọn "Theo cảm xúc" mà câu mẫu không còn hợp lệ cho giọng đang khóa -> cảnh báo (render sẽ đọc kiểu Sống)."""
        cid = shots.get("char")
        if not isinstance(cid, str) or not cid:
            return []
        try:
            cv = voices.char_voice(cid)
        except (ValueError, LookupError, OSError, TypeError):
            return []
        if cv["pick"] != "emotion" or cv["moods_ok"]:
            return []
        return [{"level": "warn", "code": "voice_moods_stale", "shot": None,
                 "msg": "Nhân vật chọn đọc theo cảm xúc nhưng chưa có câu mẫu cho giọng đang khóa: sẽ đọc theo kiểu Sống."}]

    @staticmethod
    def _platforms_arg(value) -> list[str]:
        try:
            return policy.check_platforms(value)
        except policy.PolicyError as e:
            raise ApiError("invalid", e.message)

    @_safe
    def save_shots(self, vid, shots, overwrite=False, platforms=None):
        """platforms None = không đụng platforms.json (video cũ giữ lựa chọn của nó)."""
        vid = _slug(vid, "video")
        if not isinstance(shots, dict):
            raise ApiError("invalid", "Storyboard không hợp lệ")
        plats = None if platforms is None else self._platforms_arg(platforms)
        try:
            old = json.loads((paths.DATA_ROOT / "videos" / vid / "shots.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            old = None
        if isinstance(old, dict):   # file đã có: nhịp của file thắng (⑤ có thể đã đổi sau khi ③ nạp bản này); file chưa có thì giữ nhịp bản gửi lên
            shots = {k: v for k, v in shots.items() if k != "pace"}
            if "pace" in old:
                shots["pace"] = old["pace"]
        try:
            p = store.save_shots(vid, shots, overwrite=bool(overwrite))
        except store.ExistsError:
            return {"exists": True}
        if plats is not None:
            policy.save_platforms(p.parent, plats)
        out = {"ok": True, "path": _rel(p, paths.DATA_ROOT)}
        if "pace" in shots:
            out["pace"] = shots["pace"]
        return out

    # ---- ④ ghép ảnh / ⑤ render ----
    def _vid(self, vid) -> Path:
        """Thư mục videos/<vid>: tên hợp lệ, nằm trong DATA_ROOT/videos, có shots.json."""
        vid = _slug(vid, "video")
        base = (paths.DATA_ROOT / "videos").resolve()
        vdir = (base / vid).resolve()
        if vdir.parent != base:
            raise ApiError("invalid", "Tên video không hợp lệ")
        if not (vdir / "shots.json").is_file():
            raise ApiError("state", f"Không thấy video {vid}")
        return vdir

    @staticmethod
    def _read_shots(vdir: Path) -> dict:
        try:
            d = json.loads((vdir / "shots.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ApiError("state", "Không đọc được shots.json của video")
        if not isinstance(d, dict):
            raise ApiError("state", "shots.json không hợp lệ")
        return d

    @_safe
    def set_pace(self, vid, pace):
        """Chỉ đổi khóa `pace` của shots.json; không đụng dữ liệu cảnh nên render sau chỉ ráp lại."""
        vdir = self._vid(vid)
        if not isinstance(pace, str) or pace not in script.PACE_KEYS:
            raise ApiError("invalid", "Nhịp ghép không hợp lệ")

        def write():
            d = self._read_shots(vdir)
            d["pace"] = pace
            store.atomic_write_json(vdir / "shots.json", d)
        try:   # kiểm busy và ghi cùng một khóa với _begin của runner: start_render không chụp giữa chừng
            render.RUNNER.run_if_idle(vdir.name, write)
        except render.BusyError:
            raise ApiError("busy", "Video này đang render, đợi xong hoặc hủy trước khi đổi nhịp.")
        return {"ok": True, "pace": pace}

    @staticmethod
    def _mp4(vdir: Path) -> tuple[str | None, str | None]:
        mp4 = vdir / f"{vdir.name}.mp4"
        if not mp4.is_file():
            return None, None
        try:
            return _rel(mp4, paths.DATA_ROOT), mp4.resolve().as_uri()
        except ValueError:
            return None, None

    @staticmethod
    def _caption(vdir: Path) -> str | None:
        try:
            return (vdir / "caption.txt").read_text(encoding="utf-8")
        except OSError:
            return None

    def _pose(self, vdir: Path, pose) -> str:
        """Tư thế phải nằm trong tập keyframe mà shots.json của video này dùng (không dựa vào assets.poses())."""
        allowed = {s["keyframe"] for s in self._read_shots(vdir).get("shots", []) if s.get("keyframe")}
        if not isinstance(pose, str) or pose not in allowed:
            raise ApiError("invalid", "Tư thế không thuộc video này")
        return pose

    @staticmethod
    def _seed(seed) -> int:
        if isinstance(seed, bool) or not isinstance(seed, int) or seed < 1:
            raise ApiError("invalid", "Seed phải là số nguyên từ 1")
        return seed

    @staticmethod
    def _hero_poses(shots: dict) -> list[str]:
        out: list[str] = []
        seen: set[str] = set()
        for s in shots.get("shots", []):
            kf = s.get("keyframe")
            if isinstance(kf, str) and kf and kf not in seen:
                seen.add(kf)
                out.append(kf)
        c, loc, prod = shots.get("char"), shots.get("location"), shots.get("product")
        if c and loc:
            kdir = paths.DATA_ROOT / "chars" / str(c) / "keyframes" / str(loc)
            for d in ((kdir / str(prod)) if prod else None, kdir):
                if d and d.is_dir():
                    for p in sorted(d.glob("*.png")):
                        if p.stem not in seen:
                            seen.add(p.stem)
                            out.append(p.stem)
        return out

    @staticmethod
    def _one_shot_action_presets() -> list[dict]:
        return [
            {"id": a["id"], "label": a["label"], "category": a["category"]}
            for a in actions_mod.list_actions()
            if a.get("one_shot_ok")
        ]

    @_safe
    def render_preflight(self, vid):
        vdir = self._vid(vid)
        r = render.preflight(vdir.name)
        shots = self._read_shots(vdir)
        mp4_p = vdir / f"{vdir.name}.mp4"
        draft_p = vdir / "work" / "draft_preview.mp4"
        return {
            **r,
            "mp4_url": self._mp4(vdir)[1],
            "inline_video_url": self._media_srv.url_for(mp4_p) if mp4_p.is_file() else None,
            "draft_video_url": self._media_srv.url_for(draft_p) if draft_p.is_file() else None,
            "render_opts": render.render_opts_of(shots),
            "hero_poses": self._hero_poses(shots),
            "action_presets": self._one_shot_action_presets(),
            "bgm_list": self._bgm_list(),
            "encoder": self._encoder_label(),
        }

    @_safe
    def render_start(self, vid, mode="all"):
        self._render_guard()
        vdir = self._vid(vid)
        if mode not in render.MODES:
            raise ApiError("invalid", "Chế độ render không hợp lệ")
        if self._policy_job(vdir.name):   # render lại giữa lúc kiểm thì kết quả kiểm gắn nhầm vào mp4 mới
            raise ApiError("state", "Đang kiểm policy video này, đợi xong hoặc hủy rồi render.")
        if render.RUNNER.active():   # trả "bận" ngay, không chờ preflight (có thể mất vài chục giây)
            raise ApiError("busy", "Đang chạy một việc khác, đợi xong hoặc hủy trước.")
        pf = render.preflight(vdir.name)
        if not pf["ok"]:
            bad = next(c for c in pf["checks"] if not c["ok"])
            raise ApiError("preflight", f"{bad['label']}. {bad.get('fix') or ''}".strip())
        try:
            return {"job": render.RUNNER.start_render(vdir.name, mode)}
        except render.BusyError as e:
            raise ApiError("busy", str(e))

    @_safe
    def render_status(self, vid):
        vdir = self._vid(vid)
        shots = self._read_shots(vdir)
        st = render.RUNNER.status(vdir.name, "render")
        prog = st.get("progress")
        mp4, mp4_url = self._mp4(vdir)
        state, message, log_tail = st["state"], st.get("message") or "", st.get("log_tail")
        if state == "idle" and prog:
            if prog["stage"] == "done" and mp4:
                state = "done"
            elif prog["stage"] == "error":
                state, message = "error", prog.get("error") or "Lần chạy trước dừng giữa chừng"
                log_tail = render._tail(vdir / "work" / "log_app.txt")
        stats = render.load_stats()
        est = render.estimate_remaining(shots, prog if state == "running" else None, render.k_factor(stats))
        used = render.read_used(vdir.name)
        changed = render.changed_shots(shots, used, render.keyframe_stamps(shots))
        kept = sum(1 for s in shots.get("shots", []) if s.get("id") not in changed
                   and (vdir / "work" / "shots" / f"{s.get('id')}.mp4").is_file())
        shot_urls = {}
        for s in shots.get("shots", []):
            sid = s.get("id")
            sp = vdir / "work" / "shots" / f"{sid}.mp4"
            if sid and sp.is_file():
                u = self._media_srv.url_for(sp)
                if u:
                    shot_urls[sid] = u
        mp4_p = vdir / f"{vdir.name}.mp4"
        draft_p = vdir / "work" / "draft_preview.mp4"
        return {"state": state, "progress": prog, "message": message, "changed": changed, "kept": kept,
                "pace": script.pace_of(shots), "pace_changed": render.pace_changed(shots, used),
                "render_opts": render.render_opts_of(shots),
                "render_opts_changed": render.render_opts_changed(shots, used),
                "hero_poses": self._hero_poses(shots),
                "action_presets": self._one_shot_action_presets(),
                "elapsed": prog.get("elapsed") if prog else None,
                "estimate_min": round(est, 1), "estimate_note": "" if stats else render.ESTIMATE_NOTE,
                "mp4": mp4, "mp4_url": mp4_url,
                "inline_video_url": self._media_srv.url_for(mp4_p) if mp4_p.is_file() else None,
                "draft_video_url": self._media_srv.url_for(draft_p) if draft_p.is_file() else None,
                "shot_urls": shot_urls,
                "bgm_list": self._bgm_list(),
                "encoder": self._encoder_label(),
                "caption": self._caption(vdir), "log_tail": log_tail,
                "interrupted": bool(st.get("interrupted")),
                "order": [{"id": s.get("id"), "type": s.get("type")} for s in render.pipeline_order(shots)]}

    @_safe
    def set_render_opts(self, vid, opts):
        """Lưu render_opts (độ phân giải, karaoke, safe-zone, BGM, PiP, fast_draft) không cần render lại cảnh AI."""
        vdir = self._vid(vid)
        clean = render.normalize_render_opts(opts)

        def write():
            d = self._read_shots(vdir)
            d["render_opts"] = clean
            store.atomic_write_json(vdir / "shots.json", d)

        try:
            render.RUNNER.run_if_idle(vdir.name, write)
        except render.BusyError:
            raise ApiError("busy", "Video này đang render, đợi xong hoặc hủy trước khi đổi cài đặt.")
        return {"ok": True, "render_opts": clean}

    @_safe
    def preview_draft_video(self, vid):
        """Dựng video nháp 720p (0 giây GPU ComfyUI) và trả URL phát inline."""
        vdir = self._vid(vid)
        t0 = time.monotonic()
        try:
            out = render.build_fast_draft(vdir.name, data_root=paths.DATA_ROOT)
        except Exception as e:
            raise ApiError("render", f"Không dựng được bản nháp nhanh: {e}")
        return {"ok": True, "url": self._media_srv.url_for(out), "seconds": round(time.monotonic() - t0, 2)}

    @_safe
    def pick_video_file(self):
        return self._pick_one("Chọn clip B-roll cận sản phẩm", ("Video (*.mp4;*.mov;*.webm;*.mkv)",))

    @_safe
    def add_product_broll(self, pid, token, slug=None, label=""):
        pid = _slug(pid)
        src = self._picked_path(token, "clip video")
        try:
            item = broll_mod.add_broll_clip(pid, src, slug=slug, label=label, data_root=paths.DATA_ROOT)
        except ValueError as e:
            raise ApiError("invalid", str(e))
        except FileNotFoundError as e:
            raise ApiError("not_found", str(e))
        item["url"] = self._media_srv.url_for(item["video"]) if item.get("exists") else None
        return {"ok": True, "item": item}

    @_safe
    def delete_product_broll(self, pid, slug):
        pid = _slug(pid)
        try:
            ok = broll_mod.delete_broll_clip(pid, slug, data_root=paths.DATA_ROOT)
        except ValueError as e:
            raise ApiError("invalid", str(e))
        return {"ok": ok}

    @_safe
    def list_bgm(self):
        return {"items": self._bgm_list()}

    @_safe
    def pick_bgm_file(self):
        return self._pick_one("Chọn file nhạc nền BGM", ("Audio (*.mp3;*.ogg;*.wav;*.m4a)",))

    @_safe
    def add_bgm(self, token, name=""):
        src = self._picked_path(token, "nhạc nền")
        if src.suffix.lower() not in {".ogg", ".mp3", ".wav", ".m4a"}:
            raise ApiError("invalid", "Nhạc nền phải là .ogg/.mp3/.wav/.m4a")
        bdir = paths.DATA_ROOT / "bgm"
        bdir.mkdir(parents=True, exist_ok=True)
        stem = broll_mod._slugify(name or src.stem)
        dst = bdir / f"{stem}{src.suffix.lower()}"
        shutil.copy2(src, dst)
        return {"ok": True, "id": stem, "items": self._bgm_list()}

    @_safe
    def render_cancel(self, vid):
        render.RUNNER.cancel(self._vid(vid).name)
        return {"ok": True}

    @_safe
    def keyframe_poses(self, vid):
        return render.keyframe_poses(self._vid(vid).name)

    @_safe
    def keyframe_candidates(self, vid, pose):
        vdir = self._vid(vid)
        return render.keyframe_candidates(vdir.name, self._pose(vdir, pose))

    @_safe
    def keyframe_generate(self, vid, pose, start_seed=1, count=2):
        self._render_guard()
        vdir = self._vid(vid)
        pose = self._pose(vdir, pose)
        start = self._seed(start_seed)
        if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= 8:
            raise ApiError("invalid", "Số ảnh mỗi lần phải từ 1 đến 8")
        seeds = ",".join(str(n) for n in range(start, start + count))
        try:
            return {"job": render.RUNNER.start_keyframes(vdir.name, pose, seeds)}
        except render.BusyError as e:
            raise ApiError("busy", str(e))

    @_safe
    def keyframe_status(self, vid, pose):
        vdir = self._vid(vid)
        pose = self._pose(vdir, pose)
        st = render.RUNNER.status(vdir.name, "keyframes")
        if st["state"] != "idle" and st.get("pose") not in (None, pose):   # việc của tư thế khác
            return {"state": "idle", "progress": None, "message": ""}
        if st["state"] == "done":   # gộp điểm + chụp bảng xem lại; làm lại nhiều lần vẫn đúng
            try:
                render.merge_scores(render._kf_ctx(vdir.name, None)[3] / "_cand")
                render.snapshot_review(vdir.name, pose)
            except OSError:
                log.warning("không gộp được điểm keyframe của %s", vdir.name)
        return {"state": st["state"], "progress": st.get("progress"), "message": st.get("message") or ""}

    @_safe
    def keyframe_pick(self, vid, pose, seed, overwrite=False):
        vdir = self._vid(vid)
        pose, seed = self._pose(vdir, pose), self._seed(seed)
        if render.RUNNER.active():   # không đổi khung khi đang tạo keyframe hay đang render (có thể đang đọc khung)
            raise ApiError("busy", "Đang chạy một việc khác, đợi xong hoặc hủy trước.")
        try:
            r = render.keyframe_pick(vdir.name, pose, seed, overwrite=bool(overwrite))
        except store.ExistsError:
            return {"exists": True}
        except FileNotFoundError as e:
            raise ApiError("state", str(e))
        except RuntimeError as e:
            raise ApiError("pipeline", str(e))
        return {"ok": True, **r}

    @_safe
    def video_info(self, vid):
        vdir = self._vid(vid)
        shots = self._read_shots(vdir)
        mp4, mp4_url = self._mp4(vdir)
        st = render.RUNNER.status(vdir.name, "render")
        return {"vid": vdir.name, "shots": shots, "product": shots.get("product"), "char": shots.get("char"),
                "location": shots.get("location"), "mp4": mp4, "mp4_url": mp4_url,
                "caption": self._caption(vdir), "interrupted": bool(st.get("interrupted")),
                "policy": self._policy_label(vdir), "platforms": policy.load_platforms(vdir),
                "platform_options": policy.platform_options()}

    @staticmethod
    def _startfile(path: Path) -> None:
        opener = getattr(os, "startfile", None)
        if opener is None:
            raise ApiError("state", "Chỉ mở được trên Windows")
        opener(str(path))

    @_safe
    def open_video(self, vid):
        vdir = self._vid(vid)
        mp4 = vdir / f"{vdir.name}.mp4"
        if not mp4.is_file():
            raise ApiError("state", "Chưa có video để mở")
        self._startfile(mp4)
        return {"ok": True}

    @_safe
    def open_folder(self, vid):
        self._startfile(self._vid(vid))
        return {"ok": True}

    @_safe
    def open_log(self, vid):
        log_path = self._vid(vid) / "work" / "log_app.txt"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_path.touch(exist_ok=True)
        self._startfile(log_path)
        return {"ok": True}

    @_safe
    def has_active_render(self):
        return {"active": render.RUNNER.active(), "vid": render.RUNNER.active_vid()}

    @_safe
    def cancel_all_renders(self):
        render.RUNNER.cancel_all()
        return {"ok": True}

    # ---- phiên bản và cập nhật ----
    @_safe
    def app_version(self):
        """can_update: chỉ exe phát hành chạy ngoài repo mới tự thay được chính nó."""
        return {"version": updater.VERSION, "can_update": bool(paths.FROZEN and paths.STANDALONE)}

    @_safe
    def update_check(self):
        try:
            return updater.check()
        except updater.UpdateError as e:
            raise ApiError("update", str(e))

    @_safe
    def update_install(self):
        """Tải + kiểm SHA-256 + thay exe, rồi mở bản mới và đóng cửa sổ này."""
        if not (paths.FROZEN and paths.STANDALONE):
            raise ApiError("update", "Chạy từ mã nguồn: cập nhật bằng git pull.")
        if render.RUNNER.active() or self._voice_busy():
            raise ApiError("busy", "Đang render hoặc xử lý giọng. Chờ xong rồi cập nhật.")
        exe = Path(sys.executable)
        try:
            r = updater.install(exe)
        except updater.UpdateError as e:
            raise ApiError("update", str(e))
        log.info("đã cập nhật lên %s, mở lại app", r["version"])
        threading.Thread(target=self._relaunch, args=(exe,), daemon=True).start()
        return {"ok": True, "version": r["version"]}

    @staticmethod
    def _relaunch(exe: Path):
        import subprocess
        time.sleep(1.0)   # để lời gọi API kịp trả về giao diện
        # exe một file mở exe một file khác: bỏ biến của PyInstaller để bản mới tự giải nén riêng
        env = {k: v for k, v in os.environ.items() if not k.startswith("_PYI_") and k != "_MEIPASS2"}
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([str(exe)], cwd=str(exe.parent), env=env, creationflags=flags, close_fds=True)
        import webview
        for w in list(webview.windows):
            w.destroy()

    # ---- giọng (Đợt 6a) ----
    @staticmethod
    def _voice_guard():
        if render.RUNNER.active():
            raise ApiError("busy", "Đang render, đợi xong rồi hãy làm việc với giọng.")

    def _voice_busy(self) -> bool:
        live = ("queued", "running", "pending")
        self._voice_jobs = [j for j in self._voice_jobs if self.jobs.status(j)["state"] in live]
        return bool(self._voice_jobs) or self._voice_writing or self._trial_job == "pending"

    def _render_guard(self):
        """Render/keyframe không chạy chung với việc giọng (cùng GPU, cùng char.json)."""
        if self._voice_busy():
            raise ApiError("busy", "Đang xử lý giọng (đọc thử, thêm mẫu hoặc khóa), đợi xong hoặc hủy trước.")

    @staticmethod
    def _vcall(fn, *a, **k):
        """Lỗi của voices → ApiError: ValueError = invalid, LookupError = state, script lỗi = pipeline."""
        try:
            return fn(*a, **k)
        except ValueError as e:
            raise ApiError("invalid", str(e))
        except LookupError as e:
            raise ApiError("state", str(e))
        except voices.Cancelled:
            raise ApiError("cancelled", "Đã hủy")
        except RuntimeError as e:
            raise ApiError("pipeline", str(e))

    @staticmethod
    def _vjob(argv, cancel, **k) -> str:
        try:
            return voices.run_script(argv, cancel=cancel, **k)
        except voices.Cancelled:
            raise JobError("cancelled", "Đã hủy")
        except RuntimeError as e:
            raise JobError("pipeline", str(e))

    @_safe
    def voice_library(self):
        chars = []
        for c in chars_mod.list_chars():
            try:
                chars.append({"id": c["id"], "name": c["name"], "thumb": c.get("thumb"),
                              "voice": voices.char_voice(c["id"])})
            except ValueError:
                continue
        return {"voices": voices.library(), "chars": chars, "trial_hint_s": voices.TRIAL_HINT_S}

    @_safe
    def voice_char(self, cid):
        v = self._vcall(voices.char_voice, cid)
        return {**v, "default_line": voices.default_line(cid)}

    @_safe
    def voice_devices(self):
        out = self._vcall(voices.run_script, voices.cmd_devices(), timeout=30)
        return {"devices": [ln.strip() for ln in out.splitlines() if ln.strip()]}

    def _pick_one(self, label: str, types: tuple) -> dict:
        import webview
        if not webview.windows:
            return {"token": None, "name": None}
        sel = webview.windows[0].create_file_dialog(webview.OPEN_DIALOG, file_types=types)
        if not sel:
            return {"token": None, "name": None}
        tok = uuid.uuid4().hex[:8]
        self._audio_picked[tok] = Path(sel[0])
        return {"token": tok, "name": Path(sel[0]).name}

    @_safe
    def pick_audio_file(self):
        """Chọn file âm thanh/video làm giọng mẫu. Trả {token, name}; voice_add nhận token, không nhận đường dẫn."""
        return self._pick_one("audio", ("Âm thanh, video (*.wav;*.mp3;*.m4a;*.ogg;*.flac;*.aac;*.mp4;*.mov;*.webm)",
                                        "Mọi file (*.*)"))

    @_safe
    def pick_consent_file(self):
        return self._pick_one("consent", ("Bản đồng ý (*.pdf;*.jpg;*.jpeg;*.png;*.docx)", "Mọi file (*.*)"))

    def _picked_path(self, tok, what: str) -> Path:
        p = self._audio_picked.get(tok) if isinstance(tok, str) else None
        if not p or not p.is_file():
            raise ApiError("invalid", f"Chưa chọn {what}")
        return p

    @staticmethod
    def _sec(v, what: str):
        if v is None or v == "":
            return None
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            raise ApiError("invalid", f"{what} phải là số giây không âm")
        return round(float(v), 2)

    @_safe
    def voice_add(self, src, name, consent, file=None, consent_file=None, start=None, end=None, device=None):
        """Thêm giọng mẫu (src "import" | "record") qua voice_ref.py. Không gán cho nhân vật nào. -> {job}"""
        self._voice_guard()
        if not isinstance(name, str) or not voices.NAME_RE.match(name):
            raise ApiError("invalid", "Tên chỉ dùng chữ thường không dấu, số, - và _")
        if (paths.DATA_ROOT / "voices" / f"{name}.wav").exists() or (paths.DATA_ROOT / "voices" / f"{name}.json").exists():
            raise ApiError("exists", "Đã có giọng tên này, chọn tên khác.")
        if consent == "file":
            consent = "file:" + str(self._picked_path(consent_file, "file bản đồng ý"))
        consent = self._vcall(voices.consent_ok, consent)
        if src == "import":
            a, b = self._sec(start, "Từ giây"), self._sec(end, "Đến giây")
            if a is not None and b is not None and b <= a:
                raise ApiError("invalid", "Đến giây phải lớn hơn Từ giây")
            argv = voices.cmd_import(self._picked_path(file, "file giọng mẫu"), name, consent, a, b)
            stdin, timeout = None, 600
        elif src == "record":
            dev = device if isinstance(device, str) and device.strip() else None
            argv, stdin, timeout = voices.cmd_record(name, consent, dev), "\n", 600
        else:
            raise ApiError("invalid", "Nguồn giọng không hợp lệ")

        def run(cancel, progress):
            progress("Đang xử lý giọng mẫu (Whisper chép lời)")
            self._vjob(argv, cancel, stdin_text=stdin, timeout=timeout)
            try:
                return {"voice": voices.get_voice(name)}
            except ValueError as e:
                raise JobError("pipeline", str(e))
        jid = self._start("voice_add", run)
        self._voice_jobs.append(jid)
        return {"job": jid}

    @_safe
    def voice_set_text(self, name, text):
        return {"voice": self._vcall(voices.set_ref_text, name, text)}

    @_safe
    def voice_save_style(self, cid, pick, speed, moods=None):
        """moods: `dir` của voice_moods (rel trong mood-trial); chỉ có nghĩa khi pick == "emotion"."""
        self._voice_guard()
        md = None
        if pick == "emotion" and moods is not None:
            md = self._moods_dir(cid, moods)
        return {"voice": self._vcall(voices.save_style, cid, pick, speed, md)}

    def _moods_dir(self, cid, rel) -> Path:
        """Bản câu mẫu vừa tạo phải thuộc nhân vật này và tạo cho đúng giọng đang khóa (for_ref.txt)."""
        cv = self._vcall(voices.char_voice, cid)
        base = voices.mood_trial_root().resolve()
        bad = ApiError("invalid", "Bản câu mẫu không hợp lệ hoặc đã cũ, hãy tạo lại.")
        if not isinstance(rel, str) or not rel or Path(rel).is_absolute():
            raise bad
        try:
            md = (base / rel).resolve()
            parts = md.relative_to(base).parts
            if len(parts) != 2 or parts[0] != cid or not md.is_dir():
                raise bad
            for_ref = (md / "for_ref.txt").read_text(encoding="utf-8").strip()
        except (ValueError, OSError):
            raise bad
        if not cv["ref_wav"] or for_ref != cv["ref_wav"]:
            raise bad
        return md

    def _trial_guard(self):
        with self._voice_lock:
            if self._trial_running():
                raise ApiError("busy", "Đang tạo câu mẫu / đọc thử, đợi xong hoặc hủy trước.")

    @_safe
    def voice_revert(self, cid):
        self._voice_guard()
        self._trial_guard()
        return {"voice": self._vcall(voices.revert, cid)}

    @_safe
    def voice_lock(self, cid, name):
        """Khóa giọng cho nhân vật: voice_ref.py preset --pick --char --apply (bản cũ vào voice.history)."""
        self._voice_guard()
        self._trial_guard()
        self._vcall(voices.get_voice, name)
        if self._vcall(voices.char_voice, cid)["name"] == name:
            raise ApiError("state", "Nhân vật đang dùng giọng này rồi.")
        with self._voice_lock:
            if self._voice_writing:
                raise ApiError("busy", "Đang khóa giọng, đợi xong.")
            self._voice_writing = True
        try:
            self._vcall(voices.run_script, voices.cmd_lock(name, cid), timeout=120)
        finally:
            self._voice_writing = False
        return {"ok": True, "voice": voices.char_voice(cid)}

    def _trial_running(self) -> bool:
        if self._trial_job == "pending":
            return True
        return bool(self._trial_job) and self.jobs.status(self._trial_job)["state"] in ("queued", "running")

    @_safe
    def voice_trial(self, cid, name, text, pick=None, speed=None, free=False):
        """Đọc thử: gen_voice (2 seed) + pick_voice. ComfyUI đang bật mà chưa cho dỡ → {need_free: True}."""
        self._voice_guard()
        v = self._vcall(voices.get_voice, name)
        cv = self._vcall(voices.char_voice, cid)
        pick = cv["pick"] if pick is None else pick
        if pick not in voices.PICKS:
            raise ApiError("invalid", "Kiểu giọng không hợp lệ")
        speed = self._vcall(voices.check_speed, cv["speed"] if speed is None else speed)
        line = text.strip() if isinstance(text, str) else ""
        if not line or len(line) > 300:
            raise ApiError("invalid", "Câu đọc thử phải có chữ và không quá 300 ký tự")
        with self._voice_lock:   # kiểm + giữ chỗ cùng lúc: hai lần bấm liền không chạy 2 VoxCPM2
            if self._trial_running():
                raise ApiError("busy", "Đang đọc thử một giọng khác, đợi xong hoặc hủy trước.")
            self._trial_job = "pending"
        try:
            st = comfy.status().get("state")
            if st == "busy":
                raise ApiError("busy", "ComfyUI đang làm việc, đợi xong rồi đọc thử.")
            if st != "off" and not free:
                self._trial_job = None
                return {"need_free": True}
            if st != "off":
                comfy.free()
        except BaseException:
            self._trial_job = None
            raise
        d = voices.trial_root() / cid / uuid.uuid4().hex[:8]
        ref = str(paths.DATA_ROOT / v["wav"])

        def run(cancel, progress):
            d.mkdir(parents=True, exist_ok=True)
            batch = d / "lines.json"
            batch.write_text(json.dumps([{"id": "t1", "text": line}], ensure_ascii=False), encoding="utf-8")
            progress("Đang đọc (VoxCPM2)")
            self._vjob(voices.cmd_gen(ref, v["ref_text"], batch, d), cancel, timeout=900)
            progress("Đang kiểm chữ (Whisper)")
            # "emotion" chọn bản như "lively" (pick_voice.py không có style emotion)
            self._vjob(voices.cmd_pick(batch, d, "lively" if pick == "emotion" else pick, speed), cancel, timeout=600)
            info = (json.loads((d / "picks.json").read_text(encoding="utf-8")) or {}).get("t1") or {}
            return {"rel": (d / "t1.wav").relative_to(voices.trial_root()).as_posix(), "voice": name,
                    "seconds": info.get("seconds"), "similarity": info.get("similarity"),
                    "heard": info.get("heard"), "pick": pick, "speed": speed}
        try:
            self._trial_job = self._start("voice_trial", run)
        except BaseException:
            self._trial_job = None
            raise
        self._voice_jobs.append(self._trial_job)
        return {"job": self._trial_job}

    @_safe
    def voice_moods(self, cid, free=False):
        """Tạo 4 câu mẫu cảm xúc (mood_refs + prosody_pick) cho giọng đang khóa -> {job} | {need_free: True}."""
        self._voice_guard()
        cv = self._vcall(voices.char_voice, cid)
        if not cv["ref_wav"]:
            raise ApiError("invalid", "Nhân vật chưa có giọng")
        with self._voice_lock:
            if self._trial_running():
                raise ApiError("busy", "Đang đọc thử một giọng khác, đợi xong hoặc hủy trước.")
            self._trial_job = "pending"
        try:
            st = comfy.status().get("state")
            if st == "busy":
                raise ApiError("busy", "ComfyUI đang làm việc, đợi xong rồi tạo câu mẫu.")
            if st != "off" and not free:
                self._trial_job = None
                return {"need_free": True}
            if st != "off":
                comfy.free()
        except BaseException:
            self._trial_job = None
            raise
        root = voices.mood_trial_root()
        d = root / cid / uuid.uuid4().hex[:8]
        ref_rel = cv["ref_wav"]
        ref = str(paths.DATA_ROOT / ref_rel)

        def run(cancel, progress):
            d.mkdir(parents=True, exist_ok=True)
            (d / "for_ref.txt").write_text(ref_rel, encoding="utf-8")
            progress("Đang đọc 4 câu mẫu (VoxCPM2)")
            self._vjob(voices.cmd_mood_refs(ref, d), cancel, timeout=1800)
            jobs = []
            for k in voices.MOOD_KEYS:
                try:
                    text = (d / k / "text.txt").read_text(encoding="utf-8").strip()
                except OSError:
                    raise JobError("pipeline", f"Thiếu lời câu mẫu '{k}' (mood_refs không tạo ra)")
                jobs.append({"key": k, "dir": str(d / k), "text": text})
            jobs_f, report_f = d / "jobs.json", d / "report.json"
            jobs_f.write_text(json.dumps(jobs, ensure_ascii=False), encoding="utf-8")
            progress("Đang chọn bản đọc đúng chữ (Whisper)")
            self._vjob(voices.cmd_mood_pick(jobs_f, report_f, d / "picked"), cancel, timeout=1200)
            rep = json.loads(report_f.read_text(encoding="utf-8"))
            rel = d.relative_to(root).as_posix()
            out = {}
            for j in jobs:
                best = (rep.get(j["key"]) or {}).get("best") or {}
                wav = d / "picked" / f"{j['key']}.wav"
                out[j["key"]] = {"rel": f"{rel}/picked/{j['key']}.wav" if wav.is_file() else None, "text": j["text"],
                                 "similarity": best.get("sim"), "seconds": best.get("sec")}
            return {"dir": rel, "moods": out}
        try:
            self._trial_job = self._start("voice_moods", run)
        except BaseException:
            self._trial_job = None
            raise
        self._voice_jobs.append(self._trial_job)
        return {"job": self._trial_job}

    @_safe
    def voice_tempo(self, rel, speed):
        """Nghe bản Đọc thử gần nhất ở tốc độ khác: atempo trên bản gốc, không đọc lại."""
        p = self._vcall(voices.audio_path, "trial", rel)
        s = self._vcall(voices.check_speed, speed)
        take = self._vcall(voices.trial_take, p.parent)
        dst = p.parent / f"tempo_{int(round(s * 100))}.wav"
        if not dst.is_file():
            self._vcall(voices.run_script, voices.cmd_tempo(take, dst, s), timeout=60)
        return {"rel": dst.relative_to(voices.trial_root().resolve()).as_posix()}

    @_safe
    def audio_data(self, kind, rel=None, cid=None):
        p = self._vcall(voices.audio_path, kind, rel, cid)
        if p.stat().st_size > 20_000_000:
            raise ApiError("invalid", "File âm thanh quá lớn để nghe trong app")
        return {"data_url": "data:audio/wav;base64," + base64.b64encode(p.read_bytes()).decode("ascii")}

    # ---- policy ----
    @staticmethod
    def _policy_file() -> Path:
        """File policy người dùng đặt ở DATA_ROOT nếu có; không thì bản mặc định đóng gói kèm app."""
        user = paths.DATA_ROOT / policy.POLICY_REL
        if user.is_file():
            return user
        return Path(paths.RES_ROOT) / "ugc_studio" / "policies" / Path(policy.POLICY_REL).name

    def _policy_label(self, vdir: Path) -> str | None:
        """unchecked|fail|pass; None khi không chọn kiểm TikTok, hoặc chưa có policy.json và chưa có mp4. Chỉ đọc."""
        if "tiktok" not in policy.load_platforms(vdir):
            return None
        if not (vdir / "policy.json").is_file() and not (vdir / f"{vdir.name}.mp4").is_file():
            return None
        return policy.compute_status(policy.load(vdir), policy.fingerprint(vdir, self._policy_file()))

    def _policy_job(self, vid: str) -> str | None:
        jid = self._policy_jobs.get(vid)
        if jid and self.jobs.status(jid)["state"] == "running":
            return jid
        return None

    def _policy_view(self, vdir: Path) -> dict:
        with self._policy_lock:
            d = policy.refresh(vdir, self._policy_file())
        jid = self._policy_job(vdir.name)
        items = d.get("items") or []
        return {"status": d["status"], "items": items, "manual": d.get("manual") or {},
                "required": policy.required_manual(items), "checked_at": d.get("checked_at"),
                "stale": bool(d.get("stale")), "running": jid is not None, "job": jid,
                "platforms": policy.load_platforms(vdir), "platform_options": policy.platform_options()}

    @_safe
    def set_platforms(self, vid, platforms):
        """Chọn nền tảng cần kiểm policy cho video có sẵn. Không đụng policy.json: tích lại thì kết quả cũ còn nguyên."""
        vdir = self._vid(vid)
        plats = self._platforms_arg(platforms)
        if self._policy_job(vdir.name):
            raise ApiError("state", "Đang kiểm policy video này, đợi xong hoặc hủy rồi đổi.")
        return {"platforms": policy.save_platforms(vdir, plats), "policy": self._policy_label(vdir)}

    @_safe
    def policy_status(self, vid):
        return self._policy_view(self._vid(vid))

    def _free_poses(self) -> list[str]:
        meta = render._pose_meta() or {}
        # thiếu khóa product = có sản phẩm, khớp render.py (.get("product", True)) — review #4
        return sorted(n for n, m in meta.items() if isinstance(m, dict) and m.get("product", True) is False)

    def _fix_ctx(self, vid):
        vdir = self._vid(vid)
        shots = self._read_shots(vdir)
        product = self._product(_slug(shots.get("product")))
        refs = list((product.get("refs") or {}).keys())
        return vdir, shots, refs

    @_safe
    def policy_fix_options(self, vid, shot):
        vdir, shots, refs = self._fix_ctx(vid)
        s = next((x for x in shots.get("shots", []) if isinstance(x, dict) and x.get("id") == shot), None)
        if s is None:
            raise ApiError("invalid", f"Không có cảnh {shot}")
        poses = self._free_poses()
        default_ref = "pair" if "pair" in refs else "label_closeup" if "label_closeup" in refs else (refs[0] if refs else None)
        return {"shot": shot, "type": s.get("type"), "refs": refs, "default_ref": default_ref, "poses": poses,
                "default": "pose" if s.get("type") == "talk" and poses else "insert"}

    @_safe
    def policy_fix(self, vid, shot, action, ref=None, pose=None):
        vdir, shots, refs = self._fix_ctx(vid)
        vid = vdir.name
        if render.RUNNER.active():   # render hoặc tạo keyframe (④ có thể đang làm tư thế sắp bị đổi) — review #3
            raise ApiError("busy", "Đang chạy một việc khác (render hoặc tạo keyframe), đợi xong hoặc hủy rồi sửa.")
        if self._policy_job(vid):
            raise ApiError("state", "Đang kiểm policy video này, đợi xong hoặc hủy rồi sửa.")
        if action == "insert" and ref not in refs:
            raise ApiError("invalid", "Ảnh thật không có trong sản phẩm")
        if action == "pose" and pose not in self._free_poses():
            raise ApiError("invalid", "Tư thế không thuộc nhóm không cầm sản phẩm")
        try:
            new = policy.fix_shot(shots, shot, action, ref=ref, pose=pose)
        except policy.PolicyError as e:
            raise ApiError(e.kind, e.message)
        items = check_shots(new)
        err = next((i for i in items if i["level"] == "error"), None)
        if err:
            raise ApiError("invalid", err["msg"])
        store.save_shots(vid, new, overwrite=True)
        with self._policy_lock:
            policy.refresh(vdir, self._policy_file())
        return {"ok": True, "next": "4" if any(i["level"] == "keyframe" for i in items) else "5",
                "issues": script.split_issues(items)}

    @_safe
    def policy_tick(self, vid, code, value):
        vdir = self._vid(vid)
        if not isinstance(value, bool):
            raise ApiError("invalid", "Giá trị ô tick không hợp lệ")
        try:
            with self._policy_lock:
                policy.refresh(vdir, self._policy_file())   # hết hạn trước khi tick, để ô M2/M3 cũ không sống lại
                policy.set_tick(vdir, code, value)
        except policy.PolicyError as e:
            raise ApiError(e.kind, e.message)
        return self._policy_view(vdir)

    @_safe
    def policy_check(self, vid):
        vdir = self._vid(vid)
        vid = vdir.name
        if "tiktok" not in policy.load_platforms(vdir):
            raise ApiError("state", "Video này không chọn kiểm policy TikTok Shop.")
        if not (vdir / f"{vid}.mp4").is_file():
            raise ApiError("state", "Chưa có video để kiểm. Render video trước.")
        if render.RUNNER.status(vid, "render")["state"] == "running":
            raise ApiError("state", "Video đang được render, đợi xong rồi kiểm.")
        if self._policy_job(vid):
            raise ApiError("state", "Đang kiểm policy video này.")
        pfile = self._policy_file()
        if not pfile.is_file():
            raise ApiError("state", "Không tìm thấy file policy")
        try:
            policy.read_timeline(vdir)
        except policy.PolicyError as e:
            raise ApiError("state", e.message)
        shots = self._read_shots(vdir)
        product = self._product(_slug(shots.get("product")))

        def run(cancel, progress):
            # vân tay lấy TRƯỚC khi đọc caption/cắt khung: đầu vào đổi giữa chừng thì kết quả lưu ra sẽ hết hạn
            fp0 = policy.fingerprint(vdir, pfile)
            progress("Đang kiểm luật kịch bản")
            timeline = policy.read_timeline(vdir)
            real = {s["id"]: s["dur"] for s in timeline}
            rendered = {**shots, "shots": [{**s, "dur": real.get(s.get("id"), s.get("dur"))}
                                           for s in shots.get("shots", []) if isinstance(s, dict)]}
            s_items = policy.script_items(rendered, product, self._caption(vdir), self._product_poses())
            facts = list((product.get("facts") or {}).get("items") or [])
            s7 = check_shots(shots) + script.facts_warnings(shots, facts)
            s_items += [{"code": "S7", "level": i["level"], "msg": i["msg"], "shot": i.get("shot"),
                         "frame": None, "hint": None} for i in s7 if i["level"] in ("error", "warn")]
            progress("Đang cắt khung và nhờ Claude soi")
            res = policy.run_frame_check(vdir, product, pfile.read_text(encoding="utf-8"), self._bridge(cancel),
                                         paths.DATA_ROOT)
            if cancel.is_set():
                raise BridgeError("cancelled")
            frames_rel = {(sid, n): _rel(vdir / "policy" / "frames" / f"{sid}_{n}.png", paths.DATA_ROOT)
                          for sid, n, _ in policy.frame_times(timeline)}
            f_items = policy.frame_items(res, timeline, frames_rel, bool(policy.real_refs(product, paths.DATA_ROOT)))
            with self._policy_lock:
                data = policy.refresh(vdir, pfile)   # đọc lại ngay trước khi ghi: giữ tick người dùng vừa bấm
                data.pop("status", None)
                data.update({"items": s_items + f_items, "checked_at": datetime.now().isoformat(timespec="seconds"),
                             "policy_file": policy.POLICY_REL, "frames_checked": True, "stale": False,
                             "inputs_sha": fp0})
                policy.save(vdir, data)
            return self._policy_view(vdir)
        jid = self.jobs.start("policy", run)   # không vào _session_jobs: đổi phiên sản phẩm không hủy lần kiểm
        self._policy_jobs[vid] = jid
        return {"job": jid}

    # ---- Cài đặt lần đầu (đợt 7) ----
    @staticmethod
    def _setup_dir() -> Path:
        return install_cfg.path().parent       # %LOCALAPPDATA%\UGCStudio (UGC_INSTALL_JSON đổi được, dùng cho test)

    def _setup_q(self) -> "setup_runner.SetupRunner":
        if self._setup is None:
            import urllib.request
            self._setup = setup_runner.SetupRunner(
                self._setup_dir() / "install_state.json", opener=urllib.request.urlopen,
                run=setup_runner._default_run, log_dir=paths.LOGS)
        return self._setup

    @staticmethod
    def _object_info():
        """object_info của ComfyUI đang chạy (timeout ngắn); chưa chạy thì None. Không bao giờ bật hay tắt ComfyUI."""
        try:
            d = comfy._http_json("/object_info", 3)
        except Exception:
            return None
        return d if isinstance(d, dict) and d else None

    @staticmethod
    def _setup_present() -> dict[str, bool]:
        r = install_cfg.resolved()
        py = r["pipeline_py"]
        return {
            "comfy": (Path(r["comfy_dir"]) / "main.py").is_file(),
            "models": Path(r["models_dir"]).is_dir(),
            "pipeline": bool(shutil.which(py)) if py == "python" else Path(py).is_file(),
            "voice": Path(r["vox_py"]).is_file() and Path(r["whisper_py"]).is_file(),
            "ocr": Path(r["ocr_py"]).is_file(),
            "ffmpeg": bool(install_cfg.get("ffmpeg") or shutil.which("ffmpeg")),
        }

    def _setup_saved(self) -> dict:
        try:
            d = json.loads((self._setup_dir() / "install_state.json").read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _setup_unfinished(self, present_ok: bool = False) -> bool:
        """Còn dòng chưa xong. Máy đủ đồ rồi (present_ok) thì dòng lỗi mà kiểm "có đủ đồ" đã phủ (venv, comfy, ffmpeg, uv…)
        không bắt cài lại. Dòng model-* lỗi vẫn tính tới khi model đó có trên máy: _setup_present chỉ thấy thư mục model."""
        left = [i for i in self._setup_saved().get("items", []) if isinstance(i, dict)
                and i.get("status") not in ("done", "reuse")]
        if present_ok:
            is_model = lambda i: str(i.get("id", "")).startswith("model-")
            left = [i for i in left if i.get("status") != "error" or is_model(i)]
            if any(i.get("status") == "error" for i in left):
                ok = self._models_installed()
                left = [i for i in left if not (i.get("status") == "error" and str(i["id"]).removeprefix("model-") in ok)]
        return bool(left)

    @staticmethod
    def _models_installed() -> set[str]:
        try:
            d = models_mod.scan(install_cfg.resolved()["models_dir"])
        except Exception:
            log.warning("không quét được model khi kiểm dòng cài lỗi", exc_info=True)
            return set()
        return {m.get("id") for m in d.get("models", []) if m.get("state") == "installed"}

    @staticmethod
    def _setup_sample() -> bool:
        return any(f.parent.name != "_setup_test" for f in (paths.DATA_ROOT / "videos").glob("*/shots.json"))

    @_safe
    def setup_status(self):
        missing = [k for k, ok in self._setup_present().items() if not ok]
        unfinished = self._setup_unfinished(present_ok=not missing)
        out = {"needed": bool(missing) or unfinished, "missing": missing, "unfinished": unfinished,
               "sample": self._setup_sample()}
        if unfinished:
            try:
                out["resume"] = json.loads((self._setup_dir() / "install_choice.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
        return out

    def _setup_detect_now(self, object_info) -> dict:
        """detect cho setup_runner.plan: ComfyUI có sẵn (ưu tiên bản tương thích), ffmpeg, venv dùng lại."""
        comfy_found = None
        for d in setup_detect.comfy_candidates():
            c = setup_detect.comfy_compat(d, object_info=object_info)
            if comfy_found is None or (c["ok"] and not comfy_found["compat"]["ok"]):
                comfy_found = {"dir": str(d), "compat": c}
        present = self._setup_present()
        ff = install_cfg.get("ffmpeg") or shutil.which("ffmpeg")
        r = install_cfg.resolved()
        rt = install_cfg.get("runtime_dir")
        n = lambda p: os.path.normcase(os.path.normpath(str(p)))

        def app_owned(*pys) -> bool:      # venv do app cài (<runtime>\venvs): để plan() theo dấu hash requirements
            return bool(rt) and any(n(p).startswith(n(Path(rt) / "venvs") + os.sep) for p in pys)

        reuse = set()
        if present["voice"] and not app_owned(r["vox_py"], r["whisper_py"]):
            reuse.add("venv-voice")
        if present["ocr"] and not app_owned(r["ocr_py"]):
            reuse.add("venv-ocr")
        # "python" trần (chưa cấu hình): từ mã nguồn / exe trong repo là cách chạy cũ nên dùng lại;
        # exe độc lập trên máy sạch thì phải tạo venv riêng, không mượn python hệ thống.
        if present["pipeline"] and (r["pipeline_py"] != "python" or not paths.STANDALONE) and not app_owned(r["pipeline_py"]):
            reuse.add("venv-pipeline")
        return {"comfy": comfy_found, "ffmpeg": ff, "reuse": reuse}

    @_safe
    def setup_probe(self):
        def run(cancel, progress):
            progress("Đang kiểm máy…")
            info = hw.probe(fresh=True)
            oi = self._object_info()
            det = self._setup_detect_now(oi)
            self._setup_probe = {"info": info, "detect": det, "nodes_checked": oi is not None}
            cf = det["comfy"]
            comfy_out = None
            if cf:
                c = cf["compat"]
                comfy_out = {"dir": cf["dir"], **c, "nodes_checked": oi is not None}
            present = self._setup_present()
            found = []
            if comfy_out:
                state = "update" if c.get("update_to") else "reuse" if c["ok"] else "old"
                found.append({"id": "comfy", "label": f"ComfyUI {c.get('version') or '?'} · {cf['dir']}", "state": state})
            else:
                found.append({"id": "comfy", "label": "ComfyUI", "state": "missing"})
            found.append({"id": "models", "label": f"Model ({install_cfg.resolved()['models_dir']})",
                          "state": "reuse" if present["models"] else "missing"})
            found.append({"id": "ffmpeg", "label": "ffmpeg", "state": "reuse" if present["ffmpeg"] else "missing"})
            found.append({"id": "claude", "label": "Claude (CLI)", "state": "reuse" if shutil.which("claude") else "missing"})
            return {"info": info, "hw": setup_detect.check_hw(info), "comfy": comfy_out, "found": found}
        return {"job": self.jobs.start("setup_probe", run)}

    @staticmethod
    def _setup_choice(choice, *, need_all=True) -> dict:
        if not isinstance(choice, dict):
            raise ApiError("invalid", "Lựa chọn nơi cài không hợp lệ")
        out = {}
        for g in setup_detect.GROUPS:
            v = choice.get(g)
            if isinstance(v, str) and v.strip():
                out[g] = v.strip()
            elif need_all:
                raise ApiError("invalid", "Chưa chọn đủ nơi cài (model, runtime, dữ liệu, thư mục tạm)")
        if choice.get("comfy") in ("reuse", "own"):
            out["comfy"] = choice["comfy"]
        out["yaml_consent"] = choice.get("yaml_consent") is True
        return out

    @staticmethod
    def _extras(extras) -> set[str]:
        if extras is None:
            return set()
        if not isinstance(extras, (list, tuple, set)) or not all(isinstance(x, str) for x in extras):
            raise ApiError("invalid", "Danh sách model tải thêm không hợp lệ")
        return set(extras)

    @_safe
    def setup_suggest(self):
        info = hw.probe()
        choice = setup_detect.suggest(info)
        cur = self._setup_current()
        return {"disks": info.get("disks") or [], "choice": choice, "current": cur, "reasons": dict(setup_detect.REASONS),
                "need_gb": dict(setup_detect.NEED_GB), "warnings": setup_detect.warnings({**choice, **cur}, info)}

    @staticmethod
    def _setup_current() -> dict[str, str]:
        """Chỗ đang dùng của từng nhóm khi thư mục đó có thật (máy đang chạy được): màn cài hiện nó thay vì gợi ý mới."""
        r = install_cfg.resolved()
        cand = {"models": r["models_dir"], "tmp": r["tmp_dir"], "runtime": install_cfg.get("runtime_dir") or ""}
        if install_cfg.get("data_root") or not paths.STANDALONE:     # exe sạch: data mặc định chưa phải dữ liệu người dùng
            cand["data"] = r["data_root"]
        return {g: str(p) for g, p in cand.items() if p and Path(p).is_dir()}

    def _yaml_needed(self, c: dict) -> bool:
        """ComfyUI có sẵn (không do app cài) mà thư mục model chưa nằm trong extra_model_paths.yaml của nó."""
        cf = (self._setup_probe.get("detect") or {}).get("comfy")
        if not cf or c.get("comfy") == "own" or not c.get("models"):
            return False
        compat = cf.get("compat") or {}
        if not compat.get("ok") or compat.get("owned"):
            return False
        cd = Path(cf["dir"])
        n = lambda p: os.path.normcase(os.path.normpath(str(p)))
        mp = n(c["models"])
        roots = [p for p, _ in models_mod._yaml_base_paths(cd / "extra_model_paths.yaml")] + [cd / "models"]
        return not any(mp == n(r) for r in roots)     # ComfyUI chỉ đọc base_path/<folder>/, thư mục con sâu hơn không thấy

    @_safe
    def setup_check(self, choice):
        c = self._setup_choice(choice, need_all=False)
        return {"warnings": setup_detect.warnings({g: c[g] for g in setup_detect.GROUPS if g in c}, hw.probe()),
                "yaml_needed": self._yaml_needed(c)}

    @_safe
    def setup_licenses(self, extras=None):
        return setup_detect.licenses(models_mod.load_catalog(), self._extras(extras))

    @_safe
    def setup_start(self, choice, extras=None, agreed=False):
        if agreed is not True:
            raise ApiError("license", "Cần đồng ý các giấy phép trước khi tải.")
        c = self._setup_choice(choice)
        ex = self._extras(extras)
        q = self._setup_q()
        if q.busy():                                   # kiểm trước khi đụng install.json
            raise ApiError("busy", "Đang cài rồi, đợi xong hoặc tạm dừng.")
        det = self._setup_detect_now(self._object_info())
        items = setup_runner.plan(c, det, ex)
        r = install_cfg.resolved()
        n = lambda p: os.path.normcase(os.path.normpath(str(p)))
        want = {"models_dir": c["models"], "data_root": c["data"], "tmp_dir": c["tmp"]}
        # chỉ ghi khóa người dùng thật sự đổi; khóa đang lấy từ biến môi trường thì luôn ghi (lần mở sau có thể không có env)
        changed = {k: v for k, v in want.items() if n(v) != n(r[k]) or os.environ.get(install_cfg.ENV_OF[k])}
        with setup_runner._cfg_lock:
            before = install_cfg.load()
            if changed:
                install_cfg.save({**before, **changed})
        try:
            q.start(items)
        except setup_runner.SetupError as e:
            with setup_runner._cfg_lock:               # chỉ hoàn lại các khóa vừa đổi, không đè khóa runner đã ghi
                cur = install_cfg.load()
                for k in changed:
                    if k in before:
                        cur[k] = before[k]
                    else:
                        cur.pop(k, None)
                install_cfg.save(cur)
            raise ApiError(e.kind, "Đang cài rồi, đợi xong hoặc tạm dừng." if e.kind == "busy" else e.message)
        try:
            (self._setup_dir() / "install_choice.json").write_text(
                json.dumps({"choice": c, "extras": sorted(ex), "agreed": True}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            log.warning("không ghi được install_choice.json")
        return {"ok": True, "items": len(items)}

    @_safe
    def setup_pause(self):
        self._setup_q().pause()
        return {"ok": True}

    @_safe
    def setup_resume(self):
        self._setup_q().resume()
        return {"ok": True}

    @_safe
    def setup_retry(self, item_id):
        if not isinstance(item_id, str):
            raise ApiError("invalid", "Mã mục không hợp lệ")
        self._setup_q().retry(item_id)
        return {"ok": True}

    @_safe
    def setup_progress(self):
        return {**self._setup_q().snapshot(), "log_dir": str(paths.LOGS)}

    @_safe
    def comfy_update(self):
        d = install_cfg.get("comfy_dir")
        if not d or not setup_detect.comfy_compat(Path(d), object_info=None)["owned"]:
            raise ApiError("owned", "ComfyUI này không do app cài, app không tự cập nhật.")
        import urllib.request

        def run(cancel, progress):
            progress("Đang cập nhật ComfyUI…")
            setup_runner.comfy_update(d, opener=urllib.request.urlopen, run=setup_runner._default_run,
                                      log=lambda line: log.info("comfy_update: %s", line))
            return {"ok": True}
        return {"job": self.jobs.start("comfy_update", run)}

    @_safe
    def setup_comfy_dir(self, path):
        """Người dùng chỉ thư mục ComfyUI có sẵn: chỉ lưu đường dẫn vào install.json, không ghi vào thư mục đó."""
        if not isinstance(path, str) or not (Path(path) / "main.py").is_file():
            raise ApiError("invalid", "Thư mục này không có main.py của ComfyUI.")
        cfg = install_cfg.load()
        cfg.pop("comfy_owned", None)    # bản của người dùng: không để cờ "do app cài" của lần cài cũ sót lại
        cfg["comfy_dir"] = str(Path(path))
        install_cfg.save(cfg)
        return {"ok": True}

    @staticmethod
    def _copy_shot_assets(shot: dict, src: Path, dst: Path) -> None:
        """Chép file mà cảnh tham chiếu theo đường dẫn tương đối (nằm trong thư mục video mẫu) sang thư mục render thử."""
        root = src.resolve()

        def walk(v):
            if isinstance(v, str):
                if v and len(v) < 260 and ("/" in v or "\\" in v or "." in v[-5:]):
                    try:
                        f = (src / v).resolve()
                        f.relative_to(root)
                    except (ValueError, OSError):
                        return
                    if f.is_file():
                        t = dst / f.relative_to(root)
                        t.parent.mkdir(parents=True, exist_ok=True)
                        shutil.copy2(f, t)
            elif isinstance(v, dict):
                for x in v.values():
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
        walk(shot)

    @_safe
    def setup_test_render(self):
        """Render thử 1 cảnh (khoảng 3 giây) từ video mẫu có sẵn, qua đúng đường render của app."""
        self._render_guard()
        if render.RUNNER.active():
            raise ApiError("busy", "Đang chạy một việc khác, đợi xong hoặc hủy trước.")
        base = paths.DATA_ROOT / "videos"
        sample = next((f for f in sorted(base.glob("*/shots.json")) if f.parent.name != "_setup_test"), None)
        if sample is None:
            raise ApiError("state", "Chưa có video mẫu để render thử.")
        data = json.loads(sample.read_text(encoding="utf-8"))
        shots = [s for s in data.get("shots", []) if isinstance(s, dict)][:1]
        if not shots:
            raise ApiError("state", "Video mẫu không có cảnh nào.")
        vid = "_setup_test"
        vdir = base / vid
        if vdir.exists() and not (vdir / SETUP_TEST_MARK).is_file():
            raise ApiError("state", "Thư mục videos/_setup_test đã có và không do app tạo, nên không render thử được.")
        vdir.mkdir(parents=True, exist_ok=True)
        (vdir / SETUP_TEST_MARK).write_text("do app tạo để render thử, tự xóa khi xong", encoding="utf-8")
        self._copy_shot_assets(shots[0], sample.parent, vdir)
        (vdir / "shots.json").write_text(
            json.dumps({**data, "id": vid, "overlays": [], "shots": shots}, ensure_ascii=False, indent=2), encoding="utf-8")

        def run(cancel, progress):
            try:
                progress("Đang render thử 1 cảnh…")
                try:
                    render.RUNNER.start_render(vid, "full")
                except render.BusyError as e:
                    raise JobError("busy", str(e))
                while True:
                    if cancel.is_set():
                        render.RUNNER.cancel(vid)
                    st = render.RUNNER.status(vid, "render")
                    if st["state"] != "running":
                        break
                    time.sleep(1)
                if st["state"] != "done":
                    raise JobError("render", st.get("message") or "Render thử không xong.")
                mp4 = vdir / f"{vid}.mp4"
                return {"ok": True, "bytes": mp4.stat().st_size if mp4.is_file() else 0}
            finally:
                if (vdir / SETUP_TEST_MARK).is_file():      # chỉ xóa thư mục do chính app tạo
                    shutil.rmtree(vdir, ignore_errors=True)
        return {"job": self.jobs.start("setup_test_render", run)}


    # ---- kho công thức kịch bản ----
    def _load_pattern_opt(self, pattern_id):
        if pattern_id in (None, ""):
            return None
        try:
            return patterns_mod.get_pattern(pattern_id)
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def list_patterns(self, category=None, platform=None, status=None, q=None):
        return {"patterns": patterns_mod.list_patterns(category, platform=platform, status=status, q=q)}

    @_safe
    def get_pattern(self, pid):
        try:
            return {"pattern": patterns_mod.get_pattern(pid)}
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def save_pattern(self, pid, data, overwrite=True):
        try:
            return {"pattern": patterns_mod.save_pattern(pid, data, overwrite=bool(overwrite))}
        except FileExistsError:
            raise ApiError("exists", f"Công thức '{pid}' đã tồn tại")
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def delete_pattern(self, pid):
        try:
            return {"deleted": patterns_mod.delete_pattern(pid)}
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def pick_video_file(self):
        return self._pick_one("video", ("Video mẫu (*.mp4;*.mov;*.webm;*.mkv;*.m4v)", "Mọi file (*.*)"))

    @_safe
    def analyze_video_to_library(self, source_type, value, category="chung", pid="", name="", use_claude=False):
        st = str(source_type or "").strip().lower()
        if st not in ("url", "file"):
            raise ApiError("invalid", "Loại nguồn chỉ nhận 'url' hoặc 'file'")
        try:
            if st == "url":
                clean_val = video_ingest.validate_video_url(str(value or ""))
            else:
                tok = str(value or "").strip()
                if tok in self._audio_picked:
                    clean_val = self._picked_path(tok, "video mẫu")
                else:
                    cand = Path(tok).resolve()
                    try:
                        cand.relative_to(Path(paths.DATA_ROOT).resolve())
                    except ValueError:
                        raise ApiError("invalid", "Hãy chọn file video bằng nút chọn file")
                    clean_val = video_ingest.validate_video_file(cand)
        except ValueError as e:
            raise ApiError("invalid", str(e))

        clean_pid = ""
        if isinstance(pid, str) and pid.strip():
            try:
                clean_pid = patterns_mod._key(pid.strip(), "công thức")
            except ValueError as e:
                raise ApiError("invalid", str(e))

        def run(cancel, progress):
            try:
                return video_ingest.ingest_video_source(
                    st, clean_val,
                    category=str(category or "chung"),
                    pid=clean_pid,
                    name=str(name or ""),
                    use_claude=bool(use_claude),
                    bridge=self._bridge(cancel) if use_claude else None,
                    progress=progress,
                )
            except ValueError as e:
                raise ApiError("invalid", str(e))
        return {"job": self._start("learn_video", run)}

    @_safe
    def list_pattern_refs(self):
        return {"refs": pattern_ingest.list_refs()}

    @_safe
    def ingest_rea_video_ref(self, out_dir, slug, category="chung"):
        try:
            ref = pattern_ingest.ingest_rea_video(out_dir, slug, category=category, enforce_root=True)
            return {"ref": ref}
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def draft_pattern_from_refs(self, slugs, pid, name, category="chung"):
        try:
            pat = pattern_ingest.draft_pattern_from_refs(slugs, pid, name, category=category)
            return {"pattern": pat}
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def pick_rea_video_dir(self):
        import webview
        if not webview.windows:
            return {"token": None, "name": None}
        sel = webview.windows[0].create_file_dialog(webview.FOLDER_DIALOG)
        if not sel:
            return {"token": None, "name": None}
        p = Path(sel[0])
        tok = uuid.uuid4().hex[:8]
        self._picked_dirs[tok] = p
        return {"token": tok, "name": p.name}

    @_safe
    def ingest_rea_video_token(self, token, slug, category="chung"):
        if token not in self._picked_dirs:
            raise ApiError("invalid", "Thư mục chưa được chọn qua hộp thoại")
        try:
            ref = pattern_ingest.ingest_rea_video(self._picked_dirs[token], slug, category=category, enforce_root=False)
            return {"ref": ref}
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def synthesize_pattern_from_refs(self, slugs, pid, name, category="chung"):
        if not isinstance(slugs, list) or not slugs:
            raise ApiError("invalid", "Cần chọn ít nhất 1 video mẫu")
        clean_pid = patterns_mod._key(pid, "công thức") if isinstance(pid, str) else None
        if not clean_pid:
            raise ApiError("invalid", "Mã công thức không hợp lệ")

        def run(cancel, progress):
            progress("Claude đang tổng hợp công thức từ các video mẫu")
            try:
                pat = pattern_ingest.synthesize_pattern_with_claude(
                    slugs, clean_pid, str(name or clean_pid), category=category, bridge=self._bridge(cancel)
                )
            except ValueError as e:
                raise ApiError("invalid", str(e))
            return {"pattern": pat}
        return {"job": self._start("synth_pattern", run)}

    @_safe
    def restore_default_patterns(self):
        restored = patterns_mod.restore_defaults()
        return {"restored": restored, "patterns": patterns_mod.list_patterns()}

    @_safe
    def extract_pattern_from_video(self, vid, pid, name, platforms=None, framework="custom"):
        vdir = self._vid(vid)
        try:
            pat = patterns_mod.extract_pattern_from_video(
                vdir.name, pid, name, platforms=platforms, framework=framework or "custom"
            )
            return {"pattern": pat}
        except ValueError as e:
            raise ApiError("invalid", str(e))

    # ---- Kho Hook Bank ----
    @_safe
    def list_hooks(self, platform=None, category=None, hook_type=None, status=None, q=None):
        return {"hooks": hooks_mod.list_hooks(platform=platform, category=category, hook_type=hook_type, status=status, q=q)}

    @_safe
    def save_hook(self, hid, data, overwrite=True):
        try:
            return {"hook": hooks_mod.save_hook(hid, data, overwrite=bool(overwrite))}
        except FileExistsError:
            raise ApiError("exists", f"Hook '{hid}' đã tồn tại")
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def delete_hook(self, hid):
        try:
            return {"deleted": hooks_mod.delete_hook(hid)}
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def set_hook_status(self, hid, status):
        try:
            return {"hook": hooks_mod.set_hook_status(hid, status)}
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def restore_default_hooks(self):
        restored = hooks_mod.restore_defaults()
        return {"restored": restored, "hooks": hooks_mod.list_hooks()}

    # ---- Kho Action & Clip Tái Dùng ----
    def _attach_clip_urls(self, clips: list[dict]) -> list[dict]:
        out = []
        for cl in clips:
            url = self._media_srv.url_for(paths.DATA_ROOT / cl["rel"]) if cl.get("rel") else None
            out.append({**cl, "url": url})
        return out

    @_safe
    def list_actions(self, category=None, action_type=None, status=None, q=None, char=None, location=None, product=None):
        items = actions_mod.list_actions(
            category=category, action_type=action_type, status=status, q=q,
            char=char, location=location, product=product,
        )
        for it in items:
            it["clips"] = self._attach_clip_urls(it.get("clips") or [])
            it["preview_url"] = next((c["url"] for c in it["clips"] if c.get("url")), None)
        return {"actions": items}

    @_safe
    def save_action(self, key, data, overwrite=True):
        try:
            return {"action": actions_mod.save_action(key, data, overwrite=bool(overwrite))}
        except FileExistsError:
            raise ApiError("exists", f"Hành động '{key}' đã tồn tại")
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def delete_action(self, key):
        try:
            return {"deleted": actions_mod.delete_action(key)}
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def set_action_status(self, key, status):
        try:
            return {"action": actions_mod.set_action_status(key, status)}
        except ValueError as e:
            raise ApiError("invalid", str(e))

    @_safe
    def restore_default_actions(self):
        restored = actions_mod.restore_defaults()
        items = actions_mod.list_actions()
        for it in items:
            it["clips"] = self._attach_clip_urls(it.get("clips") or [])
            it["preview_url"] = next((c["url"] for c in it["clips"] if c.get("url")), None)
        return {"restored": restored, "actions": items}

    @_safe
    def list_action_clips(self, char=None, location=None, product=None):
        return {"clips": self._attach_clip_urls(actions_mod.list_action_clips(char=char, location=location, product=product))}

    @_safe
    def promote_shot_to_library(self, vid, shot_id, action_key, label=None, category=None, shared=False, prompt=None):
        vdir = self._vid(vid)
        try:
            res = actions_mod.promote_shot_to_library(
                vdir.name, shot_id, action_key,
                label=label, category=category, shared=bool(shared), prompt=prompt,
            )
        except ValueError as e:
            raise ApiError("invalid", str(e))
        except FileNotFoundError as e:
            raise ApiError("not_found", str(e))
        res["clip_url"] = self._media_srv.url_for(paths.DATA_ROOT / res["clip_rel"])
        return {"ok": True, **res}

    @_safe
    def import_action_clip(self, char, location, action_key, token, product=None, label=None, category="handheld", prompt=None, shared=False):
        src = self._picked_path(token, "clip hành động")
        try:
            res = actions_mod.import_action_clip(
                char, location, action_key, src,
                product=product or "", label=label, category=category or "handheld",
                prompt=prompt, shared=bool(shared),
            )
        except ValueError as e:
            raise ApiError("invalid", str(e))
        except FileNotFoundError as e:
            raise ApiError("not_found", str(e))
        res["clip_url"] = self._media_srv.url_for(paths.DATA_ROOT / res["clip_rel"])
        return {"ok": True, **res}

    @_safe
    def delete_action_clip(self, rel_path):
        try:
            return {"deleted": actions_mod.delete_action_clip(rel_path)}
        except ValueError as e:
            raise ApiError("invalid", str(e))
        except FileNotFoundError as e:
            raise ApiError("not_found", str(e))

    @_safe
    def clone_video_hook(self, vid, new_hook=None, pattern_id=None):
        vdir = self._vid(vid)
        sf = vdir / "shots.json"
        if not sf.is_file():
            raise ApiError("invalid", f"Video '{vid}' chưa có shots.json")
        try:
            orig = json.loads(sf.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ApiError("invalid", "shots.json bị hỏng định dạng JSON")
        pat = self._load_pattern_opt(pattern_id)

        # Cấp mã mới duy nhất: <vid>-v2, -v3... không vượt 60 ký tự
        stem = orig.get("id") or vid
        stem = re.sub(r"-v\d+$", "", str(stem))[:54]
        n = 2
        while True:
            cand = f"{stem}-v{n}"
            if SLUG.match(cand) and not (paths.DATA_ROOT / "videos" / cand).exists():
                break
            n += 1

        cloned = copy.deepcopy(orig)
        cloned["id"] = cand
        if pat is not None:
            cloned["pattern_id"] = pat["id"]
        shots = cloned.get("shots") or []
        hook_txt = str(new_hook).strip() if new_hook is not None else ""
        if hook_txt and shots and isinstance(shots[0], dict):
            if "vo" in shots[0] and not shots[0].get("line"):
                shots[0]["vo"] = hook_txt
            else:
                shots[0]["line"] = hook_txt

        dst = paths.DATA_ROOT / "videos" / cand / "shots.json"
        store.atomic_write_json(dst, cloned)
        return {"vid": cand, "shots": cloned, "path": _rel(dst, paths.DATA_ROOT)}

    # ---- dung lượng & sao lưu ----
    @_safe
    def storage_summary(self, days=7):
        try:
            return storage.storage_summary(paths.DATA_ROOT, paths.APP_TMP, bak_days=int(days))
        except (TypeError, ValueError) as e:
            raise ApiError("invalid", str(e))

    @_safe
    def cleanup_old_backups(self, days=7):
        try:
            return storage.cleanup_old_backups(paths.DATA_ROOT, days=int(days))
        except (TypeError, ValueError) as e:
            raise ApiError("invalid", str(e))

    @_safe
    def open_data_root(self):
        paths.DATA_ROOT.mkdir(parents=True, exist_ok=True)
        self._startfile(paths.DATA_ROOT)
        return {"ok": True}

    # ---- việc nền / phiên ----
    @_safe
    def active_jobs(self):
        """Danh sách các việc nền đang chạy (render, tải model, kiểm policy, giọng, Claude)."""
        jobs = []
        rvid = render.RUNNER.active_vid()
        if rvid:
            jobs.append({"kind": "render", "id": rvid, "label": f"Đang render / ghép ảnh {rvid}"})
        with self._dl_lock:
            dls = list(self._downloads.items())
        for mid, dl in dls:
            jid = dl.get("job")
            if not jid or self.jobs.status(jid)["state"] in ("queued", "running"):
                jobs.append({"kind": "download", "id": mid, "label": f"Đang tải model {mid}"})
        for vid, jid in list(self._policy_jobs.items()):
            if self.jobs.status(jid)["state"] in ("queued", "running"):
                jobs.append({"kind": "policy", "id": vid, "label": f"Đang kiểm policy {vid}"})
        if self._trial_job and self._trial_job != "pending":
            if self.jobs.status(self._trial_job)["state"] in ("queued", "running"):
                jobs.append({"kind": "voice", "id": "", "label": "Đang đọc thử / tạo câu mẫu giọng"})
        for jid in list(self._session_jobs):
            st = self.jobs.status(jid)
            if st["state"] in ("queued", "running"):
                jobs.append({"kind": "claude", "id": "", "label": st.get("step") or "Đang phân tích với Claude"})
        return {"jobs": jobs}

    @_safe
    def job_status(self, job_id):
        return self.jobs.status(job_id)

    @_safe
    def job_cancel(self, job_id):
        self.jobs.cancel(job_id)
        return {"ok": True}

    @_safe
    def close_session(self):
        """Đóng phiên sản phẩm: xóa APP_TMP/<job> của phiên này và bỏ draft."""
        for jid in self._session_jobs:
            self.jobs.cancel(jid)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and any(
                self.jobs.status(j)["state"] == "running" for j in self._session_jobs):
            time.sleep(0.02)
        self._session_jobs.clear()
        for d in self._job_dirs:
            shutil.rmtree(d, ignore_errors=True)
        self._job_dirs.clear()
        self._picked.clear()
        self._paste_dir = None
        self.draft = {}          # đối tượng mới: job cũ còn ghi vào draft cũ, không lẫn sang phiên mới
        return {"ok": True}
