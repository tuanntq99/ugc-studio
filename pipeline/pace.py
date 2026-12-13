"""Nhịp ghép: khóa nhịp, khoảng nghỉ giữa câu, khoảng tổng `dur` và phép cắt theo mốc lời (không gọi ffmpeg).

  vua = giữ cách tính cũ; gon / sat = cắt lặng đầu/cuối mỗi cảnh, chừa GAP giây sau câu.
App giữ bản sao PACE_KEYS / PACE_TOTAL ở ugc_studio/script.py (test_pace_keys_match_pipeline giữ hai bên trùng).
"""

KEYS = ("vua", "gon", "sat")
LABEL = {"vua": "Vừa", "gon": "Gọn", "sat": "Dồn dập"}
GAP = {"gon": 0.25, "sat": 0.10}
PRE = 0.02        # chừa trước lời
XFADE = 0.12      # hòa hình giữa hai cảnh
TOTAL = {"vua": (18, 25), "gon": (20, 27.5), "sat": (22.5, 31)}


def pace_of(v: dict) -> str:
    p = v.get("pace")
    return p if p in KEYS else "vua"


def tighten(shot: dict, gap: float) -> dict | None:
    """shot: {"type", "len", "st", "en"} (len = dài tiếng, giây; st/en = mốc lời đo được).
    Trả {"vin", "ain", "dur"}; không đo được lời thì None (giữ nguyên cảnh như `vua`)."""
    st, en, length = shot.get("st"), shot.get("en"), shot["len"]
    if st is None or en is None:
        return None
    ain = max(0.0, st - PRE)
    aout = min(length, en + gap - PRE)
    dur = aout - ain
    if dur <= 0 or en <= st:
        return None
    return {"vin": ain if shot["type"] == "talk" else 0, "ain": ain, "dur": dur}
