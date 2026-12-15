"""Tạo khung đầu cho một bộ nhân vật × bối cảnh × sản phẩm, chạy trên máy (Qwen-Image-Edit + fix_label).

Bước 1, tạo ứng viên (mỗi tư thế x mỗi seed) rồi xem bảng _review.jpg:
  python gen_keyframes.py --char linh --loc vanity_local --product sac-ngoc-khang
  python gen_keyframes.py --char linh --loc vanity_local --product sac-ngoc-khang --poses table_hands,free --seeds 3,4
Bước 2, chọn ứng viên đã xem bằng mắt (nhãn đúng, không chữ đôi, tay tự nhiên):
  python gen_keyframes.py --char linh --loc vanity_local --product sac-ngoc-khang --pick table_hands=s3 free=s4

Ảnh chọn lưu theo assets.keyframe_path; tư thế không cần sản phẩm (free) dùng chung mọi sản phẩm của bối cảnh đó.
Cần: char.json identity (face, keep, noun, pronouns) và locations.<loc>.ref/compose; product.json skus.<sku>
(ref, compose, noun, detect, brand_ocr, look). Tư thế: actions/poses.json.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

from PIL import Image, ImageDraw, ImageFont

from assets import ROOT, compose_prompt, keyframe_dir, keyframe_path, load, poses
from gen_compose import workflow
from gen_video import COMFY_OUT, queue, upload
from progress import Progress
from run_video import COMFY_DIR, comfy_free, comfy_start, comfy_stop, comfy_up

HERE = os.path.dirname(os.path.abspath(__file__))
COMFY_PY = os.path.join(COMFY_DIR, r".venv\Scripts\python.exe")
ENV = {**os.environ, "PYTHONIOENCODING": "utf-8"}


def ab(rel: str) -> str:
    return os.path.join(ROOT, rel)


def review_sheet(cand: str, names: list[str], ident: dict) -> str:
    """Mỗi ứng viên: ảnh toàn cảnh + ảnh phóng to vùng nhãn (để soát chữ đôi), kèm điểm mặt và điểm nhãn."""
    font = ImageFont.truetype("C:/Windows/Fonts/arial.ttf", 18)
    W, H = 300, 534
    tiles = []
    for n in names:
        img = Image.open(os.path.join(cand, n + ".png")).convert("RGB")
        t = Image.new("RGB", (W * 2, H + 30), "white")
        t.paste(img.resize((W, H)), (0, 30))
        lab = f"{n}  mặt {ident.get(n + '.png', 0):.2f}"
        rep = os.path.join(cand, n + "_work", "report.json")
        if os.path.exists(rep):
            r = json.load(open(rep, encoding="utf-8"))
            if r.get("box"):
                crop = img.crop(tuple(r["box"]))
                crop.thumbnail((W, H))
                t.paste(crop, (W, 30))
            lab += f"  nhãn {r['inliers_before']}->{r['inliers_after']} {r['status']}"
        ImageDraw.Draw(t).text((4, 4), lab, fill="black", font=font)
        tiles.append(t)
    cols = 3
    sheet = Image.new("RGB", (W * 2 * cols, (H + 30) * ((len(tiles) + cols - 1) // cols)), "white")
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * W * 2, (i // cols) * (H + 30)))
    out = os.path.join(cand, "_review.jpg")
    sheet.save(out, quality=88)
    return out


def generate(a, char: dict, loc: dict, prod: dict, sku_name: str, cand: str, pr: Progress | None = None) -> None:
    pr = pr or Progress(None)
    sku = prod["skus"][sku_name] if prod else None
    face, room = ab(char["identity"]["face"]), ab(loc["ref"])
    prop = ab(sku.get("compose_ref", sku["ref"])) if sku else None
    started = None if comfy_up() else comfy_start(os.path.join(cand, "log_comfy.txt"))
    names = []
    try:
        for pose in a.poses:
            need = poses()[pose]["product"]
            if need and not sku:
                raise SystemExit(f"Tư thế {pose} cần sản phẩm: thêm --product")
            prompt = compose_prompt(char, loc, sku if need else None, pose)
            with open(os.path.join(cand, f"{pose}.prompt.txt"), "w", encoding="utf-8") as f:
                f.write(prompt)
            imgs = [upload(p) for p in ([face, prop, room] if need else [face, room])]
            for k, s in enumerate(a.seeds, 1):
                pr.update(stage="keyframes", shot=pose, step=k, total=len(a.seeds), message=f"tạo seed {k}/{len(a.seeds)}")
                n = f"{pose}_s{s}"
                raw, out = os.path.join(cand, "raw", n + ".png"), os.path.join(cand, n + ".png")
                names.append(n)
                if os.path.exists(out):
                    continue
                os.makedirs(os.path.dirname(raw), exist_ok=True)
                t = time.time()
                h = queue(workflow(imgs, prompt, 864, 1536, s, a.steps, f"keyframes/{n}"))
                f = [i for nd in h["outputs"].values() for i in nd.get("images", [])][0]
                shutil.copy(os.path.join(COMFY_OUT, f.get("subfolder", ""), f["filename"]), raw)
                print(f"{n}: ghép {time.time() - t:.0f}s", flush=True)
                if need and (sku.get("brand_ocr") or "").strip():
                    pr.update(message="sửa nhãn")
                    cmd = [COMFY_PY, "fix_label.py", "--image", raw, "--product-json",
                           ab(f"products/{a.product}/product.json"), "--sku", sku_name, "--seeds", a.label_seeds,
                           "--out", out]
                    for attempt in (1, 2):  # ComfyUI đôi khi lỗi cấp phát VRAM (aimdo "Fault failed"): dỡ model, thử lại
                        r = subprocess.run(cmd, cwd=HERE, env=ENV, capture_output=True, text=True, encoding="utf-8")
                        if os.path.exists(out):
                            break
                        comfy_free()
                    lines = [x for x in r.stdout.splitlines() if "ĐẠT" in x or "NGƯỜI" in x]
                    print("   ", lines[-1] if lines else f"LỖI sửa nhãn, bỏ ứng viên {n}: " + r.stderr[-300:], flush=True)
                else:
                    shutil.copy(raw, out)
                    if need:
                        print(f"   bỏ qua sửa nhãn (không có brand_ocr) -> {n}.png", flush=True)
            pr.update(shot=pose, message="xong")
    finally:
        if comfy_up():
            comfy_free()
        if started is not None:
            comfy_stop(started)
    names = [n for n in names if os.path.exists(os.path.join(cand, n + ".png"))]
    ij = os.path.join(cand, "identity.json")
    pr.update(message="chấm điểm mặt")
    subprocess.run([sys.executable, "check_identity.py", "--ref", face, "--json", ij,
                    *[os.path.join(cand, n + ".png") for n in names]], cwd=HERE, env=ENV, check=True)
    ident = {os.path.basename(j["image"]): j["cosine"] for j in json.load(open(ij, encoding="utf-8"))}
    print("Xem bảng:", os.path.relpath(review_sheet(cand, names, ident), ROOT))
    print("Chọn: --pick <tư thế>=s<seed> ... (soát chữ trên nhãn bằng mắt: điểm nhãn không bắt được chữ đôi)")


def pick(a, cand: str) -> None:
    ij = os.path.join(cand, "identity.json")
    ident = {os.path.basename(j["image"]): j["cosine"] for j in json.load(open(ij, encoding="utf-8"))} \
        if os.path.exists(ij) else {}
    for item in a.pick:
        pose, seed = item.split("=")
        src = os.path.join(cand, f"{pose}_{seed}.png")
        dst = ab(keyframe_path(a.char, a.loc, a.product, pose))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy(src, dst)
        meta_path = os.path.join(os.path.dirname(dst), "keyframes.json")
        meta = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {"keyframes": {}}
        rec = {"from": os.path.relpath(src, ROOT).replace("\\", "/"), "engine": "qwen-image-edit-2511",
               "identity": ident.get(f"{pose}_{seed}.png"), "date": time.strftime("%Y-%m-%d")}
        rep = os.path.join(cand, f"{pose}_{seed}_work", "report.json")
        if os.path.exists(rep):
            r = json.load(open(rep, encoding="utf-8"))
            rec["label_inliers"] = r["inliers_after"]
        meta["keyframes"][pose] = rec
        json.dump(meta, open(meta_path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"{pose}: {rec['from']} -> {os.path.relpath(dst, ROOT)}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--char", required=True)
    ap.add_argument("--loc", required=True)
    ap.add_argument("--product", default="", help="bỏ trống: chỉ tạo tư thế không cần sản phẩm")
    ap.add_argument("--sku", help="mặc định: sku đầu tiên trong product.json")
    ap.add_argument("--poses", help="mặc định: mọi tư thế trong actions/poses.json")
    ap.add_argument("--seeds", default="1,2")
    ap.add_argument("--label-seeds", default="1,2,3", help="seed cho bước sửa nhãn (chạy hết, lấy điểm cao nhất)")
    ap.add_argument("--steps", type=int, choices=[4, 8], default=4)
    ap.add_argument("--pick", nargs="+", help="tư thế=s<seed>, chép ứng viên đã duyệt vào chỗ dùng")
    ap.add_argument("--progress", help="ghi ảnh chụp tiến độ (JSON) ra file này; bỏ trống thì không ghi gì")
    a = ap.parse_args()
    pr = Progress(a.progress)

    char = load(f"chars/{a.char}/char.json")
    loc = char["locations"][a.loc]
    prod = load(f"products/{a.product}/product.json") if a.product else None
    all_poses = poses()
    a.poses = a.poses.split(",") if a.poses else [p for p, x in all_poses.items() if prod or not x["product"]]
    a.seeds = [int(s) for s in a.seeds.split(",")]
    cand = ab(f"{keyframe_dir(a.char, a.loc, a.product)}/_cand")
    os.makedirs(cand, exist_ok=True)
    try:
        if a.pick:
            pick(a, cand)
        else:
            generate(a, char, loc, prod, a.sku or (next(iter(prod["skus"])) if prod else ""), cand, pr)
    except BaseException as e:  # ghi lỗi rồi ném tiếp như cũ
        pr.fail(str(e) or type(e).__name__)
        raise
    pr.done()


if __name__ == "__main__":
    main()
