"""Tạo ảnh bằng Z-Image-Turbo qua ComfyUI API (server phải đang chạy ở UGC_COMFY_URL, mặc định 127.0.0.1:8188).

Ví dụ:
  python gen_image.py --prompt-file ../chars/linh/sheet.prompt.txt --w 1728 --h 768 \
      --seeds 11,22,33,44 --prefix linh_sheet --out ../chars/linh/sheet
"""
import argparse
import json
import os
import shutil
import time
import urllib.request
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402

COMFY = cfg.comfy_url()
COMFY_OUTPUT = cfg.comfy_out()


def workflow(prompt: str, w: int, h: int, seed: int, steps: int, prefix: str) -> dict:
    # Z-Image-Turbo chạy cfg=1: negative prompt không có tác dụng, nên dùng ConditioningZeroOut.
    return {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": "z_image_turbo_int8_convrot.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": "qwen_3_4b_fp8_mixed.safetensors", "type": "lumina2", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "ae.safetensors"}},
        "4": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["1", 0], "shift": 3.0}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "6": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["5", 0]}},
        "7": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "8": {"class_type": "KSampler",
              "inputs": {"model": ["4", 0], "seed": seed, "steps": steps, "cfg": 1.0,
                         "sampler_name": "res_multistep", "scheduler": "simple",
                         "positive": ["5", 0], "negative": ["6", 0], "latent_image": ["7", 0], "denoise": 1.0}},
        "9": {"class_type": "VAEDecode", "inputs": {"samples": ["8", 0], "vae": ["3", 0]}},
        "10": {"class_type": "SaveImage", "inputs": {"images": ["9", 0], "filename_prefix": prefix}},
    }


def post(path: str, data: dict) -> dict:
    req = urllib.request.Request(COMFY + path, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req) as r:
        return json.load(r)


def get(path: str) -> dict:
    with urllib.request.urlopen(COMFY + path) as r:
        return json.load(r)


def run(prompt: str, w: int, h: int, seed: int, steps: int, prefix: str) -> list[str]:
    pid = post("/prompt", {"prompt": workflow(prompt, w, h, seed, steps, prefix), "client_id": str(uuid.uuid4())})["prompt_id"]
    t0 = time.time()
    while True:
        hist = get(f"/history/{pid}")
        if pid in hist:
            entry = hist[pid]
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError(json.dumps(status.get("messages", [])[-1:], ensure_ascii=False)[:2000])
            files = [img["filename"] for node in entry["outputs"].values() for img in node.get("images", [])]
            print(f"seed {seed}: {time.time() - t0:.1f}s -> {files}")
            return files
        time.sleep(1)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt-file", required=True)
    ap.add_argument("--w", type=int, default=1024)
    ap.add_argument("--h", type=int, default=1024)
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--steps", type=int, default=8)
    ap.add_argument("--prefix", default="img")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    prompt = open(a.prompt_file, encoding="utf-8").read().strip()
    os.makedirs(a.out, exist_ok=True)
    for s in [int(x) for x in a.seeds.split(",")]:
        for f in run(prompt, a.w, a.h, s, a.steps, f"{a.prefix}_s{s}"):
            shutil.copy(os.path.join(COMFY_OUTPUT, f), os.path.join(a.out, f"{a.prefix}_s{s}.png"))


if __name__ == "__main__":
    main()
