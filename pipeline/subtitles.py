"""Sinh phụ đề ASS động từng từ (Karaoke) / Tĩnh, căn chuẩn Safe-Zone TikTok Shop 9:16."""
from __future__ import annotations

from pathlib import Path

from word_align import split_display_words

# Khoảng an toàn đáy tính theo phần trăm chiều cao:
# - tiktok_shop: đặt đáy chữ phía trên thẻ giỏ hàng Product Anchor (~50-53% đáy)
# - tiktok_std : đáy chữ phía trên In-Feed CTA & caption chuẩn (~35% đáy)
# - reels      : đáy chữ phía trên UI Reels/Shorts (~28% đáy)
SAFE_ZONE_MARGIN_PCT = {
    "tiktok_shop": (0.11, 0.17, 0.42),
    "tiktok_std": (0.08, 0.15, 0.35),
    "reels": (0.08, 0.14, 0.28),
}


def safe_zone_margins(size: list[int] | tuple[int, int], safe_zone: str = "tiktok_shop") -> tuple[int, int, int]:
    """Trả về (MarginL, MarginR, MarginV) tính bằng pixel theo size=[W, H]."""
    W, H = int(size[0]), int(size[1])
    ml_pct, mr_pct, mv_pct = SAFE_ZONE_MARGIN_PCT.get(safe_zone, SAFE_ZONE_MARGIN_PCT["tiktok_shop"])
    return max(24, round(W * ml_pct)), max(24, round(W * mr_pct)), max(40, round(H * mv_pct))


def ffmpeg_filter_path(path: str) -> str:
    """Chuẩn hóa đường dẫn file ASS cho filter `ass='...'` trên Windows (escape ổ C:\\ và dấu nháy)."""
    p = Path(path).resolve().as_posix()
    return p.replace(":", r"\:").replace("'", r"\'")


def _ass_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    cs = round(sec * 100)
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def _esc_ass(txt: str) -> str:
    return (txt or "").replace("\\", "\\\\").replace("{", r"\{").replace("}", r"\}")


def _chunk_words(words: list[dict], max_words: int = 4, max_chars: int = 22) -> list[list[dict]]:
    chunks: list[list[dict]] = []
    cur: list[dict] = []
    chars = 0
    for w in words:
        wlen = len(w["word"])
        if cur and (len(cur) >= max_words or chars + 1 + wlen > max_chars):
            chunks.append(cur)
            cur, chars = [], 0
        cur.append(w)
        chars += (1 if cur[:-1] else 0) + wlen
    if cur:
        chunks.append(cur)
    return chunks


def build_ass(
    shots: list[dict],
    size: list[int] | tuple[int, int],
    *,
    style: str = "karaoke",
    safe_zone: str = "tiktok_shop",
    out_ass: str | Path,
) -> str | None:
    """Ghi file .ass UTF-8 BOM cho FFmpeg libass. style='off' -> trả None."""
    if style == "off":
        return None
    W, H = int(size[0]), int(size[1])
    ml, mr, mv = safe_zone_margins((W, H), safe_zone)
    fs = max(28, round(W * 0.056))
    outline = max(2.5, round(W / 240, 1))
    shadow = max(1.5, round(W / 480, 1))
    top_mv = max(40, round(H * 0.14))

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {W}",
        f"PlayResY: {H}",
        "ScaledBorderAndShadow: yes",
        "WrapStyle: 2",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,Segoe UI,{fs},&H00FFFFFF,&H003CEBFF,&H00120E14,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},{shadow},2,{ml},{mr},{mv},1",
        f"Style: TopSafe,Segoe UI,{fs},&H00FFFFFF,&H003CEBFF,&H00120E14,&H80000000,-1,0,0,0,100,100,0,0,1,{outline},{shadow},8,{ml},{mr},{top_mv},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events: list[str] = []

    for s in shots:
        caption = (s.get("caption") or "").strip()
        if not caption:
            continue
        c_start = float(s["start"])
        c_end = c_start + float(s["dur"])
        # Với cảnh insert/broll đặt chữ phía trên khung sản phẩm để không che nhãn thật
        st_name = "TopSafe" if s.get("type") in ("insert", "broll") else "Default"
        words = s.get("words") or []

        if style == "karaoke" and words:
            chunks = _chunk_words(words)
            for idx_c, chunk in enumerate(chunks):
                ch_end = chunks[idx_c + 1][0]["start"] if idx_c + 1 < len(chunks) else c_end
                for idx_w, w in enumerate(chunk):
                    ev_start = w["start"] if idx_w > 0 else (chunk[0]["start"] if idx_c > 0 else c_start)
                    ev_end = chunk[idx_w + 1]["start"] if idx_w + 1 < len(chunk) else ch_end
                    if ev_end <= ev_start:
                        ev_end = ev_start + 0.04
                    parts = []
                    for j, tok in enumerate(chunk):
                        t_esc = _esc_ass(tok["word"])
                        if j == idx_w:
                            parts.append(r"{\c&H003CEBFF&\fscx108\fscy108}" + t_esc + r"{\c&H00FFFFFF&\fscx100\fscy100}")
                        else:
                            parts.append(t_esc)
                    events.append(
                        f"Dialogue: 0,{_ass_time(ev_start)},{_ass_time(ev_end)},{st_name},,0,0,0,,{' '.join(parts)}"
                    )
        else:
            # Static theo từng cụm ngắn (~6 từ) nếu dài, hoặc cả câu
            chunks = _chunk_words(
                [{"word": w, "start": c_start, "end": c_end} for w in split_display_words(caption)],
                max_words=10, max_chars=44,
            )
            text_static = r"\N".join(" ".join(_esc_ass(x["word"]) for x in ch) for ch in chunks)
            events.append(
                f"Dialogue: 0,{_ass_time(c_start)},{_ass_time(c_end)},{st_name},,0,0,0,,{text_static}"
            )

    p = Path(out_ass)
    p.parent.mkdir(parents=True, exist_ok=True)
    # UTF-8 BOM đảm bảo libass trên Windows đọc chính xác dấu tiếng Việt
    p.write_text("\ufeff" + "\n".join(header + events) + "\n", encoding="utf-8")
    return str(p)

