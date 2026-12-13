"""Danh sách cảm xúc cho kiểu giọng "Theo cảm xúc" (nguồn gốc; app giữ bản sao khóa/nhãn trong voices.py).

MOODS: khóa -> {"label", "instruct", "text"}; thứ tự hoi, haohung, nhonhe, chot.
instruct: chỉ dẫn "(…)" đặt trước lời khi tạo câu mẫu bằng VoxCPM2; text: lời câu mẫu.
"""

MOODS = {
    "hoi": {
        "label": "Hỏi",
        "instruct": "Southern Vietnamese accent (Saigon), curious, playful young woman, rising questioning tone, lively",
        "text": "Ủa, cái này là gì vậy ta? Có ai dùng thử chưa?",
    },
    "haohung": {
        "label": "Hào hứng",
        "instruct": "Southern Vietnamese accent (Saigon), excited, cheerful young woman, energetic, big smile, bright voice",
        "text": "Trời ơi, xinh quá trời luôn! Mình mê cái này lắm á!",
    },
    "nhonhe": {
        "label": "Nhỏ nhẹ",
        "instruct": "Southern Vietnamese accent (Saigon), warm, caring young woman, storytelling, gentle but expressive, stressing key words",
        "text": "Lật ra sau coi thử, trên nhãn ghi rất rõ ràng.",
    },
    "chot": {
        "label": "Chốt",
        "instruct": "Southern Vietnamese accent (Saigon), urgent, persuasive young woman, upbeat, emphatic",
        "text": "Nhanh tay lên, vô giỏ hàng đặt liền đi, kẻo hết á!",
    },
}

KEYS = tuple(MOODS)


def moods_ok(voice: dict, root: str) -> bool:
    """Câu mẫu hợp lệ: đủ 4 khóa, mọi file wav có thật dưới root, và for_ref == voice.ref_wav."""
    import os
    m = voice.get("moods")
    if not isinstance(m, dict) or m.get("for_ref") != voice.get("ref_wav"):
        return False
    items = m.get("items")
    if not isinstance(items, dict):
        return False
    for k in KEYS:
        it = items.get(k)
        if not isinstance(it, dict) or not it.get("wav") or not it.get("text"):
            return False
        if not os.path.isfile(os.path.join(root, it["wav"])):
            return False
    return True


def voice_lines(shots: list, voice: dict, root: str, talk_max: float) -> list:
    """Lô câu đọc {"id","text",["max_s"],["ref_wav","ref_text"]}. ref_wav là đường dẫn tương đối theo root.

    Chỉ pick == "emotion" và câu mẫu hợp lệ mới thêm ref theo câu; còn lại y hệt cách dựng cũ."""
    use = voice.get("pick") == "emotion" and moods_ok(voice, root)
    items = voice["moods"]["items"] if use else {}
    lines = []
    for s in shots:
        if not (s.get("line") or s.get("vo")):
            continue
        j = {"id": s["id"], "text": s.get("line") or s["vo"], **({"max_s": talk_max} if s.get("type") == "talk" else {})}
        mood = s.get("mood")
        it = items.get(mood) if isinstance(mood, str) else None
        if it:
            j["ref_wav"] = it["wav"]
            j["ref_text"] = it["text"]
        lines.append(j)
    return lines
