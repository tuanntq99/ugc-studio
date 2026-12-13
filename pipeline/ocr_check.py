"""Kiểm chữ thương hiệu trên ảnh bằng EasyOCR (Apache 2.0, đọc tiếng Việt có dấu).

Chạy bằng venv riêng (%UGC_OCR_PY%):
  %UGC_OCR_PY% ocr_check.py --brand "SẮC NGỌC KHANG" a.png b.png [--json out.json]
Mỗi ảnh in: điểm khớp có dấu (strict) và bỏ dấu (loose), 0-1. Chữ dọc được thử xoay 90/270 độ.
Thêm --ref <ảnh sản phẩm thật>: recall (chữ nhãn thật đọc lại được) và inliers (SIFT khớp thiết kế nhãn).
Lưu ý: logo cách điệu (vd dấu Ắ hình giọt nước) làm OCR đọc sai cả khi vẽ đúng, nên strict chỉ để tham khảo;
cổng chính của fix_label.py là inliers.
"""
import argparse
import difflib
import json
import sys
import unicodedata

import cv2
import easyocr
import numpy as np

sys.stdout.reconfigure(encoding="utf-8")


def norm(s: str, keep_marks: bool) -> str:
    s = unicodedata.normalize("NFC", s.upper().replace("Đ", "D") if not keep_marks else s.upper())
    if not keep_marks:
        s = "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")
    return "".join(c for c in s if c.isalnum())


def match(brand: str, texts: list[str], keep_marks: bool) -> float:
    """Trung bình theo từng chữ của brand: điểm khớp tốt nhất với một đoạn con cùng độ dài trong các chữ OCR đọc được
    (OCR hay dính chữ, vd "NGOCKHANG")."""
    toks = [norm(t, keep_marks) for t in texts]
    scores = []
    for w in (norm(x, keep_marks) for x in brand.split()):
        best = 0.0
        for t in toks:
            for i in range(max(1, len(t) - len(w) + 1)):
                best = max(best, difflib.SequenceMatcher(None, w, t[i:i + len(w)]).ratio())
        scores.append(best)
    return round(sum(scores) / len(scores), 3) if scores else 0.0


def words(texts: list[str]) -> list[str]:
    return [w for t in texts for w in (norm(x, False) for x in t.split()) if len(w) >= 3 and not w.isdigit()]


def recall(ref_words: list[str], texts: list[str]) -> float:
    """Tỉ lệ chữ (bỏ dấu, >= 3 ký tự) của nhãn thật đọc lại được trên ảnh này (khớp mờ >= 0.8)."""
    got = words(texts)
    if not ref_words:
        return 0.0
    hit = sum(any(difflib.SequenceMatcher(None, w, g).ratio() >= 0.8 for g in got) for w in ref_words)
    return round(hit / len(ref_words), 3)


def sift_inliers(path: str, ref: str) -> int:
    """Số điểm đặc trưng SIFT khớp hình học (RANSAC) giữa ảnh và ảnh sản phẩm thật.
    Không phụ thuộc font: nhãn vẽ đúng thiết kế khớp nhiều hơn hẳn nhãn vẽ lại sai (đo: 83 -> 330+)."""
    sift = cv2.SIFT_create(4000)

    def feat(p):
        g = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
        s = 1000 / max(g.shape)
        return sift.detectAndCompute(cv2.resize(g, None, fx=s, fy=s), None)

    k, d = feat(path)
    kr, dr = feat(ref)
    if d is None or dr is None:
        return 0
    m = [a for a, b in cv2.BFMatcher().knnMatch(d, dr, k=2) if a.distance < 0.75 * b.distance]
    if len(m) < 8:
        return 0
    _, mask = cv2.findHomography(np.float32([k[x.queryIdx].pt for x in m]), np.float32([kr[x.trainIdx].pt for x in m]),
                                 cv2.RANSAC, 8.0)
    return int(mask.sum()) if mask is not None else 0


def read(reader, path: str) -> list[str]:
    res = reader.readtext(path, rotation_info=[90, 270], detail=1, paragraph=False)
    return [r[1] for r in res if r[2] > 0.1]


def check(reader, path: str, brand: str, ref_words: list[str] | None = None, ref: str | None = None) -> dict:
    texts = read(reader, path)
    r = {"image": path, "strict": match(brand, texts, True), "loose": match(brand, texts, False), "texts": texts}
    if ref_words is not None:
        r["recall"] = recall(ref_words, texts)
    if ref:
        r["inliers"] = sift_inliers(path, ref)
    return r


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--json")
    ap.add_argument("--ref", help="ảnh sản phẩm thật: tính thêm recall = tỉ lệ chữ trên nhãn thật đọc lại được")
    ap.add_argument("images", nargs="+")
    a = ap.parse_args()
    reader = easyocr.Reader(["vi"], gpu=False, verbose=False)
    ref_words = sorted(set(words(read(reader, a.ref)))) if a.ref else None
    if ref_words is not None:
        print("Chữ trên nhãn thật:", " ".join(ref_words))
    rows = [check(reader, p, a.brand, ref_words, a.ref) for p in a.images]
    for r in rows:
        rc = f"  recall {r['recall']:.2f}  inliers {r['inliers']}" if "recall" in r else ""
        print(f"strict {r['strict']:.2f}  loose {r['loose']:.2f}{rc}  {r['image']}  | {' / '.join(r['texts'])[:120]}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
