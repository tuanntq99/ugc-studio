"""Kiểm shots.json trước khi render: độ dài, nhịp đọc, cửa sổ InfiniteTalk, tham chiếu, câu cấm.

  python validate_shots.py ../videos/skn-22s-01/shots.json
Thoát mã 1 nếu có lỗi; cảnh báo (WARN) không chặn.
"""
import json
import os
import re
import sys

import cfg
import moods
import pace
from assets import keyframe_path, poses

POSES = poses()

ROOT = cfg.data_root()  # real-character/
TALK_MAX = 81 / 25          # 1 cửa sổ InfiniteTalk
RATE_MAX = 4.6              # âm tiết/giây, nhịp TikTok nhanh nhưng còn rõ chữ (câu mẫu Veo: 3,6)
TYPES = {"talk", "action", "insert", "library", "broll"}


def syllables(text: str) -> int:
    n = 0
    for w in re.findall(r"[^\W\d_]+|\d+", text):
        n += 2 if w.lower() == "video" else 1
    return n


def load(rel: str) -> dict:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return json.load(f)


def check(v: dict) -> list[dict]:
    """Mục {shot, level, code, msg} theo thứ tự phát hiện; level: error | warn | keyframe (thiếu khung đầu)."""
    char = load(f"chars/{v['char']}/char.json")
    prod = load(f"products/{v['product']}/product.json")
    cat = load("actions/catalog.json")
    out: list[dict] = []

    def add(level: str, code: str, msg: str, shot: str | None = None) -> None:
        out.append({"shot": shot, "level": level, "code": code, "msg": msg})

    total = sum(s["dur"] for s in v["shots"])
    pk = pace.pace_of(v)
    lo, hi = pace.TOTAL[pk]
    if not lo <= total <= hi:
        msg = f"tổng {total:.1f}s ngoài khoảng {lo:g}–{hi:g}s (nhịp {pace.LABEL[pk]})"
        if total < lo and pk != "vua":
            add("warn", "total_short", msg)   # nhịp gọn/dồn dập cắt nghỉ nên video ngắn đi: chỉ cảnh báo
        else:
            add("error", "total_range", msg)
    if v.get("location") not in char["locations"]:
        add("error", "location", f"bối cảnh '{v.get('location')}' chưa có trong char.json")

    for s in v["shots"]:
        sid, typ, dur = s["id"], s["type"], s["dur"]
        if typ not in TYPES:
            add("error", "type", f"{sid}: loại '{typ}' không hợp lệ", sid)
        text = s.get("line") or s.get("vo") or ""
        if typ == "talk":
            if not s.get("line"):
                add("error", "talk_line", f"{sid}: cảnh talk thiếu 'line'", sid)
            if dur > TALK_MAX + 1e-6:
                add("error", "talk_window", f"{sid}: talk {dur}s > {TALK_MAX:.2f}s (quá 1 cửa sổ, render gấp đôi)", sid)
        if typ in ("action", "library"):
            a = cat["actions"].get(s.get("action", ""))
            if not a:
                add("error", "action_unknown", f"{sid}: hành động '{s.get('action')}' không có trong catalog", sid)
            else:
                if dur > a["max_s"]:
                    add("error", "action_too_long", f"{sid}: {dur}s > tối đa {a['max_s']}s của '{s['action']}'", sid)
                if a["status"] != "tested":
                    add("warn", "action_untested", f"{sid}: hành động '{s['action']}' chưa render thử", sid)
        if typ in ("talk", "action", "library"):
            name = s.get("keyframe", "")
            kf = keyframe_path(v["char"], v.get("location", ""), v["product"], name) if name in POSES else None
            if not kf or not os.path.exists(os.path.join(ROOT, kf)):
                add("keyframe", "keyframe_missing",
                    f"{sid}: khung đầu '{name}' chưa có ({kf or 'tư thế không có trong actions/poses.json'}); "
                    f"tạo bằng gen_keyframes.py", sid)
        if typ == "insert":
            r = prod["refs"].get(s.get("ref", ""))
            if not r or not os.path.exists(os.path.join(ROOT, r["image"])):
                add("error", "ref_missing", f"{sid}: ảnh sản phẩm '{s.get('ref')}' không có", sid)
        if typ == "broll":
            br_key = s.get("broll")
            sku_key = s.get("sku")
            if br_key:
                br = (prod.get("broll") or {}).get(br_key)
                if not isinstance(br, dict) or not br.get("video") or not os.path.exists(os.path.join(ROOT, br["video"])):
                    add("error", "broll_missing", f"{sid}: clip B-roll '{br_key}' không có", sid)
            else:
                skus = prod.get("skus") or {}
                use_sku = sku_key or next(iter(skus), None)
                sku_d = skus.get(use_sku) if use_sku else None
                if not isinstance(sku_d, dict) or not sku_d.get("ref") or not os.path.exists(os.path.join(ROOT, sku_d["ref"])):
                    add("error", "broll_sku_missing", f"{sid}: B-roll thiếu clip và thiếu ảnh SKU '{use_sku or ''}'", sid)
        m = s.get("mood")
        if m and m not in moods.KEYS:
            add("error", "mood_unknown", f"{sid}: cảm xúc '{m}' không có", sid)
        if text:
            n = syllables(text)
            rate = n / max(dur - 0.3, 0.1)
            if rate > RATE_MAX:
                add("error", "rate", f"{sid}: {n} âm tiết / {dur}s = {rate:.1f}/s > {RATE_MAX}", sid)
            low = text.lower()
            for b in prod["banned_phrases"]:
                if re.search(rf"(?<!\w){re.escape(b.lower())}(?!\w)", low):
                    add("error", "banned", f"{sid}: có cụm cấm '{b}': {text}", sid)
        if s.get("verify_promo"):
            add("warn", "promo", f"{sid}: khuyến mãi cần người bán xác nhận còn hiệu lực", sid)

    # Quy tắc: không chèn chữ cố định (khuyến cáo, nhãn AI) vào video; khuyến cáo ghi ở caption khi đăng,
    # nhãn AI bật bằng công tắc "Nội dung do AI tạo" của TikTok (factory-plan.md, Quy tắc đăng).
    if v.get("overlays"):
        add("error", "overlays", "có 'overlays' (chữ cố định trên video); bỏ đi, khuyến cáo ghi ở caption khi đăng")
    return out


def main(path: str) -> int:
    with open(path, encoding="utf-8") as f:
        v = json.load(f)
    items = check(v)
    t = 0.0
    for s in v["shots"]:
        text = s.get("line") or s.get("vo") or ""
        print(f"  {t:5.1f}–{t + s['dur']:5.1f}  {s['id']:3} {s['type']:7} {text}")
        t += s["dur"]
    err = [i["msg"] for i in items if i["level"] != "warn"]  # thiếu khung đầu vẫn chặn render
    for i in items:
        if i["level"] == "warn":
            print("WARN", i["msg"])
    for e in err:
        print("ERR ", e)
    total = sum(s["dur"] for s in v["shots"])
    print(f"Tổng {total:.1f}s, {sum(s['type'] == 'talk' for s in v['shots'])} cảnh talk; "
          f"{'HỢP LỆ' if not err else f'{len(err)} lỗi'}")
    return 1 if err else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
