"""Ghép khung đầu từ nhiều ảnh tham chiếu bằng Qwen-Image-Edit 2511 (thay bước Gemini Nano Banana).

Ảnh 1 = nhân vật (mặt), ảnh 2 = sản phẩm, ảnh 3 = bối cảnh (tùy chọn). ComfyUI phải chạy ở 127.0.0.1:8188.
  python gen_compose.py --char ../chars/linh/identity/face_front.png --prop ../products/sac-ngoc-khang/chai_1x1.png \
      --loc ../chars/linh/locations/vanity_s4.png --prompt-file compose.txt --seeds 1,2 --steps 4 --out out/ --prefix c
Model: <models_dir> (qwen_image_edit_2511_int8_convrot, qwen_2.5_vl_7b_fp8_scaled, qwen_image_vae, Lightning LoRA).
"""
import argparse
import os
import shutil
import time

from gen_video import COMFY_OUT, queue, upload

LORA = {4: "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors",
        8: "Qwen-Image-Edit-2511-Lightning-8steps-V1.0-bf16.safetensors"}


def workflow(images: list[str], prompt: str, w: int, h: int, seed: int, steps: int, prefix: str) -> dict:
    wf = {
        "1": {"class_type": "UNETLoader",
              "inputs": {"unet_name": "qwen_image_edit_2511_int8_convrot.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader",
              "inputs": {"clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors", "type": "qwen_image", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
        "4": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["1", 0], "lora_name": LORA[steps], "strength_model": 1.0}},
        "5": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["4", 0], "shift": 3.1}},
        "6": {"class_type": "CFGNorm", "inputs": {"model": ["5", 0], "strength": 1.0}},
    }
    enc = {"clip": ["2", 0], "vae": ["3", 0], "prompt": prompt}
    for i, name in enumerate(images, 1):
        wf[f"L{i}"] = {"class_type": "LoadImage", "inputs": {"image": name}}
        enc[f"image{i}"] = [f"L{i}", 0]
    wf.update({
        "7": {"class_type": "TextEncodeQwenImageEditPlus", "inputs": enc},
        "8": {"class_type": "FluxKontextMultiReferenceLatentMethod",
              "inputs": {"conditioning": ["7", 0], "reference_latents_method": "index_timestep_zero"}},
        "9": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["7", 0]}},  # cfg 1: negative không tác dụng
        "10": {"class_type": "EmptySD3LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "11": {"class_type": "KSampler",
               "inputs": {"model": ["6", 0], "seed": seed, "steps": steps, "cfg": 1.0, "sampler_name": "euler",
                          "scheduler": "simple", "positive": ["8", 0], "negative": ["9", 0],
                          "latent_image": ["10", 0], "denoise": 1.0}},
        "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
        "13": {"class_type": "SaveImage", "inputs": {"images": ["12", 0], "filename_prefix": prefix}},
    })
    return wf


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--char", required=True, help="ảnh nhân vật (nên là cận mặt rõ)")
    ap.add_argument("--prop", help="ảnh sản phẩm (bỏ trống cho cảnh không cầm sản phẩm; khi đó ảnh 2 = bối cảnh)")
    ap.add_argument("--loc", help="ảnh bối cảnh (không người)")
    ap.add_argument("--prompt-file", required=True)
    ap.add_argument("--seeds", default="1")
    ap.add_argument("--steps", type=int, choices=[4, 8], default=4)
    ap.add_argument("--w", type=int, default=864)
    ap.add_argument("--h", type=int, default=1536)
    ap.add_argument("--prefix", default="compose")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    prompt = open(a.prompt_file, encoding="utf-8").read().strip()
    images = [upload(p) for p in [a.char, a.prop, a.loc] if p]
    os.makedirs(a.out, exist_ok=True)
    for s in [int(x) for x in a.seeds.split(",")]:
        name = f"{a.prefix}_k{a.steps}_s{s}.png"
        if os.path.exists(os.path.join(a.out, name)):
            continue
        t = time.time()
        h = queue(workflow(images, prompt, a.w, a.h, s, a.steps, f"compose/{a.prefix}_k{a.steps}_s{s}"))
        f = [img for node in h["outputs"].values() for img in node.get("images", [])][0]
        shutil.copy(os.path.join(COMFY_OUT, f.get("subfolder", ""), f["filename"]), os.path.join(a.out, name))
        print(f"{name}: {time.time() - t:.0f}s", flush=True)


if __name__ == "__main__":
    main()
