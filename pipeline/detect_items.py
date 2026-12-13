"""Khoanh sản phẩm bằng OWLv2. In JSON [{box,score,label}] ra stdout, log ra stderr.
Chạy bằng python của ComfyUI (có torch). Dùng: detect_items.py --image p [--queries ...] [--min-score 0.2]"""
import argparse
import json
import sys

import torch
from PIL import Image
from transformers import Owlv2ForObjectDetection, Owlv2Processor
from torchvision.ops import nms

MODEL = "google/owlv2-base-patch16-ensemble"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--queries", nargs="+", default=["bottle", "box", "tube", "jar", "bag", "product"])
    ap.add_argument("--min-score", type=float, default=0.2)
    a = ap.parse_args()
    img = Image.open(a.image).convert("RGB")
    proc = Owlv2Processor.from_pretrained(MODEL)
    model = Owlv2ForObjectDetection.from_pretrained(MODEL).eval()
    inputs = proc(text=[[f"a photo of a {q}" for q in a.queries]], images=img, return_tensors="pt")
    with torch.no_grad():
        out = model(**inputs)
    side = max(img.size)  # OWLv2 đệm ảnh thành vuông cạnh max(w,h)
    r = proc.post_process_grounded_object_detection(
        out, threshold=a.min_score, target_sizes=torch.tensor([[side, side]]))[0]
    boxes, scores, labels = r["boxes"], r["scores"], r["labels"]
    res = []
    if len(scores):
        keep = nms(boxes, scores, 0.5)
        for i in keep.tolist():
            x0, y0, x1, y1 = boxes[i].tolist()
            x0, y0 = max(int(x0), 0), max(int(y0), 0)
            x1, y1 = min(int(x1), img.width), min(int(y1), img.height)
            if x1 > x0 and y1 > y0:
                res.append({"box": [x0, y0, x1, y1], "score": round(float(scores[i]), 4),
                            "label": a.queries[int(labels[i])]})
    res.sort(key=lambda d: -d["score"])
    print(f"{len(res)} vật thể", file=sys.stderr)
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
