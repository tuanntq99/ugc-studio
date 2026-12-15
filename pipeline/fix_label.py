"""Sửa nhãn sản phẩm trên khung đầu (cách 1): tìm sản phẩm -> cắt, phóng to -> Qwen vẽ lại theo ảnh thật
-> dán lại -> kiểm: SIFT khớp thiết kế nhãn với ảnh thật (cổng; OCR tên thương hiệu chỉ ghi lại để tham khảo);
chưa đạt thì thử seed khác. Ảnh sản phẩm thật phải rõ (cạnh ngắn >= 600 px, 1 sản phẩm, nền sạch). Dùng được cho mọi sản phẩm.

Chạy bằng Python của ComfyUI (có torch + transformers cho OWLv2); ComfyUI phải đang chạy:
  %COMFY_DIR%/.venv/Scripts/python.exe fix_label.py --image khung.png --product-json ../products/x/product.json \
      --sku bottle --out khung_fixed.png
Khai báo trong product.json -> skus.<sku>:
  ref        ảnh sản phẩm thật, chỉ 1 sản phẩm, nhãn rõ
  look       mô tả ngắn (tiếng Anh) để Qwen hiểu vật thể
  detect     từ khóa cho OWLv2 (vd "bottle", "tube", "box")
  brand_ocr  chữ thương hiệu đúng như in trên nhãn (OCR kiểm thô)
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

import torch
from PIL import Image, ImageDraw, ImageFilter
from transformers import Owlv2ForObjectDetection, Owlv2Processor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402
from gen_compose import workflow  # noqa: E402
from gen_video import COMFY_OUT, queue, upload  # noqa: E402

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = cfg.data_root()
OCR_PY = cfg.ocr_py()
LONG = 1024  # cạnh dài của vùng cắt khi đưa vào Qwen
MIN_INLIERS = 100  # cổng: khớp thiết kế nhãn >= max(2 x trước khi sửa, 100) điểm SIFT

PROMPT = ("Picture 1 is a close-up crop of a photo showing {look}; the product label in picture 1 is "
          "blurred. Picture 2 is the real product. Redraw only the product in picture 1 so that its label, printed text, logo, colors and ornaments match "
          "picture 2 exactly: the brand text \"{brand}\" must be sharp and spelled exactly as in picture 2, "
          "including Vietnamese diacritics. Keep exactly the same position, angle, size, shape, perspective and "
          "lighting of the product. Keep any hand and fingers exactly as they are, do not add hands or fingers, "
          "keep the background and everything else in picture 1 unchanged. Photorealistic, natural reflections, no extra objects.")


def detect(img: Image.Image, query: str) -> tuple[int, int, int, int]:
    proc = Owlv2Processor.from_pretrained("google/owlv2-base-patch16-ensemble")
    model = Owlv2ForObjectDetection.from_pretrained("google/owlv2-base-patch16-ensemble").eval()
    inputs = proc(text=[[f"a photo of a {query}"]], images=img, return_tensors="pt")
    with torch.no_grad():
        out = model(**inputs)
    # OWLv2 đệm ảnh thành hình vuông cạnh = max(w, h)
    side = max(img.size)
    r = proc.post_process_grounded_object_detection(out, threshold=0.1, target_sizes=torch.tensor([[side, side]]))[0]
    if len(r["scores"]) == 0:
        raise SystemExit(f"Không tìm thấy '{query}' trong ảnh")
    # ưu tiên vật vừa chắc vừa to (sản phẩm cầm trên tay thường to hơn hộp để trên bàn)
    best = max(zip(r["scores"], r["boxes"]),
               key=lambda sb: float(sb[0]) * float((sb[1][2] - sb[1][0]) * (sb[1][3] - sb[1][1])) ** 0.5)
    x0, y0, x1, y1 = (int(v) for v in best[1].tolist())
    print(f"Tìm thấy {query}: {x0},{y0},{x1},{y1} (score {float(best[0]):.2f})")
    return max(x0, 0), max(y0, 0), min(x1, img.width), min(y1, img.height)


def crop_box(box, size, pad=0.18):
    """Nới hộp theo pad, rồi chỉnh tỉ lệ để cạnh sau khi phóng to là bội của 16."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    x0, x1 = x0 - w * pad, x1 + w * pad
    y0, y1 = y0 - h * pad, y1 + h * pad
    w, h = x1 - x0, y1 - y0
    s = LONG / max(w, h)
    tw, th = max(16, round(w * s / 16) * 16), max(16, round(h * s / 16) * 16)
    # điều chỉnh hộp cho đúng tỉ lệ tw:th, giữ tâm
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    if tw / th > w / h:
        w = h * tw / th
    else:
        h = w * th / tw
    x0, x1 = cx - w / 2, cx + w / 2
    y0, y1 = cy - h / 2, cy + h / 2
    # đẩy vào trong ảnh
    W, H = size
    dx = -x0 if x0 < 0 else (W - x1 if x1 > W else 0)
    dy = -y0 if y0 < 0 else (H - y1 if y1 > H else 0)
    x0, x1, y0, y1 = x0 + dx, x1 + dx, y0 + dy, y1 + dy
    return (int(max(x0, 0)), int(max(y0, 0)), int(min(x1, W)), int(min(y1, H))), (tw, th)


def feather_mask(size, frac=0.08) -> Image.Image:
    w, h = size
    m = Image.new("L", size, 0)
    b = int(min(w, h) * frac)
    ImageDraw.Draw(m).rectangle([b, b, w - b, h - b], fill=255)
    return m.filter(ImageFilter.GaussianBlur(b / 2))


def measure(paths: list[str], brand: str, ref: str) -> list[dict]:
    """OCR (loose = tên thương hiệu bỏ dấu) + SIFT inliers so với ảnh thật, chạy trong venv OCR."""
    with tempfile.TemporaryDirectory() as tmp:
        js = os.path.join(tmp, "o.json")
        subprocess.run([OCR_PY, os.path.join(HERE, "ocr_check.py"), "--brand", brand, "--ref", ref, "--json", js,
                        *paths], capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=True)
        with open(js, encoding="utf-8") as f:
            return json.load(f)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--product-json", required=True)
    ap.add_argument("--sku", required=True)
    ap.add_argument("--seeds", default="1,2,3")
    ap.add_argument("--first-pass", action="store_true", help="dừng ở seed đầu tiên qua cổng (nhanh hơn, dễ dính chữ đôi)")
    ap.add_argument("--steps", type=int, choices=[4, 8], default=4)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    with open(a.product_json, encoding="utf-8") as f:
        sku = json.load(f)["skus"][a.sku]
    work = os.path.splitext(a.out)[0] + "_work"
    os.makedirs(work, exist_ok=True)
    if not (sku.get("brand_ocr") or "").strip():
        shutil.copy(a.image, a.out)
        rep = {"image": a.image, "out": a.out, "box": None, "inliers_before": 0, "inliers_after": 0,
               "brand_loose": 0.0, "seed": None, "status": "skipped_no_brand"}
        with open(os.path.join(work, "report.json"), "w", encoding="utf-8") as f:
            json.dump(rep, f, ensure_ascii=False, indent=2)
        print(f"BỎ QUA: brand_ocr rỗng, giữ nguyên ảnh gốc -> {a.out}")
        return
    ref = os.path.join(ROOT, sku["ref"])
    img = Image.open(a.image).convert("RGB")
    det = detect(img, sku["detect"])
    box, (tw, th) = crop_box(det, img.size)
    crop = img.crop(box)
    crop_path = os.path.join(work, "crop.png")
    crop.resize((tw, th), Image.LANCZOS).save(crop_path)

    rw, rh = Image.open(ref).size
    if min(rw, rh) < 600:
        print(f"CẢNH BÁO: ảnh sản phẩm thật chỉ {rw}x{rh} px. Cần ảnh rõ hơn (cạnh ngắn >= 600 px, chỉ 1 sản phẩm, "
              "nền sạch), nếu không Qwen vẽ sai chữ và chép cả đồ vật lạ trong ảnh.")
    m0 = measure([crop_path], sku["brand_ocr"], ref)[0]
    before = m0["inliers"]
    print(f"Trước khi sửa: khớp nhãn {before} điểm, tên thương hiệu (bỏ dấu) {m0['loose']:.2f}")
    # Làm mờ vùng sản phẩm để Qwen không giữ lại chữ cũ (nếu không sẽ vẽ chữ mới đè lên chữ cũ);
    # hình dáng, màu và ánh sáng vẫn còn để Qwen bám theo.
    big = Image.open(crop_path)
    sx, sy = tw / crop.width, th / crop.height
    bw, bh = (det[2] - det[0]) * sx, (det[3] - det[1]) * sy
    inner = (int((det[0] - box[0]) * sx + bw * 0.06), int((det[1] - box[1]) * sy + bh * 0.06),
             int((det[2] - box[0]) * sx - bw * 0.06), int((det[3] - box[1]) * sy - bh * 0.06))
    region = big.crop(inner).filter(ImageFilter.GaussianBlur(max(tw, th) * 0.015))
    big.paste(region, inner[:2], feather_mask(region.size, 0.12))
    blur_path = os.path.join(work, "crop_blur.png")
    big.save(blur_path)
    names = [upload(blur_path), upload(ref)]
    prompt = PROMPT.format(look=sku["look"], brand=sku["brand_ocr"])
    best = (before, None, None, m0["loose"])
    for s in [int(x) for x in a.seeds.split(",")]:
        h = queue(workflow(names, prompt, tw, th, s, a.steps, f"fixlabel/s{s}"))
        f = [i for n in h["outputs"].values() for i in n.get("images", [])][0]
        fixed = os.path.join(work, f"fixed_s{s}.png")
        shutil.copy(os.path.join(COMFY_OUT, f.get("subfolder", ""), f["filename"]), fixed)
        m = measure([fixed], sku["brand_ocr"], ref)[0]
        print(f"seed {s}: khớp nhãn {m['inliers']} điểm, tên thương hiệu {m['loose']:.2f}")
        if m["inliers"] > best[0]:  # OCR chỉ ghi lại: logo cách điệu làm OCR đọc sai cả khi vẽ đúng
            best = (m["inliers"], fixed, s, m["loose"])
        if a.first_pass and best[0] >= max(2 * before, MIN_INLIERS):
            break  # mặc định chạy hết seed: bản đầu tiên qua cổng có thể bị chữ đôi, điểm SIFT cao nhất thường sạch hơn
    sc, fixed, s, brand = best
    if fixed is None:  # không bản nào hơn ảnh gốc: giữ nguyên
        shutil.copy(a.image, a.out)
        print("Không bản sửa nào tốt hơn ảnh gốc, giữ nguyên")
    else:
        patch = Image.open(fixed).convert("RGB").resize(crop.size, Image.LANCZOS)
        out = img.copy()
        out.paste(patch, box[:2], feather_mask(crop.size))
        out.save(a.out)
    status = "pass" if sc >= max(2 * before, MIN_INLIERS) else "needs_review"
    rep = {"image": a.image, "out": a.out, "box": box, "inliers_before": before, "inliers_after": sc,
           "brand_loose": brand, "seed": s, "status": status}
    with open(os.path.join(work, "report.json"), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=2)
    label = {"pass": "ĐẠT", "needs_review": "CẦN NGƯỜI XEM"}[status]
    print(f"{label}: khớp nhãn {before} -> {sc} điểm (seed {s}) -> {a.out}")


if __name__ == "__main__":
    main()
