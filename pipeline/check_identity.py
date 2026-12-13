"""So mặt trong ảnh với ảnh gốc của nhân vật (OpenCV YuNet MIT + SFace Apache 2.0, dùng thương mại được).

  python check_identity.py --ref ../chars/linh/identity/face_front.png img1.png img2.png ... [--json out.json]
Ngưỡng chuẩn của SFace là 0.363, nhưng quá thấp cho nhân vật AI. Đo trên Linh (2026-12-09):
6 khung hình đúng Linh 0.70-0.75; phụ nữ khác cùng prompt (sheet seed khác) 0.61-0.71.
Nên cổng mặc định 0.68 chỉ để lọc thô; quyết định chính là so với ảnh mốc (vd bản Gemini try5: 0.753) và mắt người.
Model: <models_dir>/face/ (mặc định lấy từ UGC_MODELS_DIR; face_detection_yunet_2023mar.onnx, face_recognition_sface_2021dec.onnx).
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
MODELS = cfg.face_models()


class FaceID:
    def __init__(self) -> None:
        self.det = cv2.FaceDetectorYN.create(os.path.join(MODELS, "face_detection_yunet_2023mar.onnx"), "", (320, 320),
                                             0.7, 0.3, 5000)
        self.rec = cv2.FaceRecognizerSF.create(os.path.join(MODELS, "face_recognition_sface_2021dec.onnx"), "")

    def embed(self, path: str) -> tuple[np.ndarray | None, int]:
        """Trả về embedding của mặt to nhất và số mặt tìm thấy."""
        img = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        scale = 1280 / max(img.shape[:2])
        if scale < 1:
            img = cv2.resize(img, None, fx=scale, fy=scale)
        self.det.setInputSize((img.shape[1], img.shape[0]))
        _, faces = self.det.detect(img)
        if faces is None or len(faces) == 0:
            return None, 0
        f = max(faces, key=lambda r: r[2] * r[3])
        return self.rec.feature(self.rec.alignCrop(img, f)), len(faces)

    def score(self, a: np.ndarray, b: np.ndarray) -> float:
        return float(self.rec.match(a, b, cv2.FaceRecognizerSF_FR_COSINE))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", required=True, help="ảnh gốc của nhân vật (cận mặt)")
    ap.add_argument("--gate", type=float, default=0.68)
    ap.add_argument("--json")
    ap.add_argument("images", nargs="+")
    a = ap.parse_args()

    fid = FaceID()
    ref, n = fid.embed(a.ref)
    if ref is None:
        sys.exit(f"Không thấy mặt trong ảnh gốc {a.ref}")
    rows = []
    for p in a.images:
        e, n = fid.embed(p)
        s = fid.score(ref, e) if e is not None else 0.0
        rows.append({"image": p, "faces": n, "cosine": round(s, 3), "pass": bool(e is not None and s >= a.gate)})
        print(f"{'ĐẠT ' if rows[-1]['pass'] else 'LỆCH'} {s:.3f}  mặt={n}  {os.path.basename(p)}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(rows, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
