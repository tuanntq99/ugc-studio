"""Tạo video từ ảnh qua ComfyUI API: Wan 2.2 TI2V-5B hoặc FramePack (kijai wrapper).

ComfyUI phải đang chạy ở 127.0.0.1:8188. Frame lưu bằng SaveImage rồi ghép mp4 bằng ffmpeg.

Lưu ý (2026-12-09): model của 2 chế độ wan/framepack đã xóa khỏi máy để lấy chỗ (đã thay bằng InfiniteTalk).
Pipeline hiện tại chỉ dùng các hàm phụ trong file này (upload, queue, frames_of, to_mp4).

  python gen_video.py wan  --image start.png --prompt-file motion.txt --seconds 10 --out out/wan.mp4
  python gen_video.py framepack --image start.png --prompt-file motion.txt --seconds 10 --out out/framepack.mp4
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request
import sys
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfg  # noqa: E402

from video_enc import video_codec_args

COMFY = cfg.comfy_url()
COMFY_OUT = cfg.comfy_out()
_SAVE_VIDEO_CACHE: bool | None = None

WAN_NEG = ("blurry, low quality, distorted face, deformed hands, extra fingers, missing fingers, four fingers, "
           "fused fingers, malformed hands, warped mouth, "
           "flicker, jitter, static frame, text, watermark, subtitles, cartoon, 3d render")


def comfy_supports_save_video() -> bool:
    """True nếu ComfyUI có cả CreateVideo và SaveVideo (tránh ghi hàng trăm file PNG rời)."""
    global _SAVE_VIDEO_CACHE
    env = (os.environ.get("UGC_COMFY_SAVE_VIDEO") or "").strip().lower()
    if env in ("0", "false", "no", "off"):
        return False
    if env in ("1", "true", "yes", "on"):
        return True
    if _SAVE_VIDEO_CACHE is not None:
        return _SAVE_VIDEO_CACHE
    try:
        with urllib.request.urlopen(COMFY + "/object_info/CreateVideo", timeout=3) as r1:
            d1 = json.load(r1)
        with urllib.request.urlopen(COMFY + "/object_info/SaveVideo", timeout=3) as r2:
            d2 = json.load(r2)
        _SAVE_VIDEO_CACHE = ("CreateVideo" in d1 and "SaveVideo" in d2)
    except Exception:
        _SAVE_VIDEO_CACHE = False
    return _SAVE_VIDEO_CACHE


def saved_video_from_history(hist: dict, prefix: str) -> str | None:
    """Tìm file .mp4 do SaveVideo ghi trong COMFY_OUT từ history API hoặc glob prefix."""
    outputs = (hist or {}).get("outputs") or {}
    for node_out in outputs.values():
        if not isinstance(node_out, dict):
            continue
        for key in ("videos", "images", "gifs"):
            for item in node_out.get(key) or []:
                if not isinstance(item, dict):
                    continue
                fn = item.get("filename") or ""
                if fn.lower().endswith(".mp4"):
                    sub = item.get("subfolder") or ""
                    cand = os.path.join(COMFY_OUT, sub, fn) if sub else os.path.join(COMFY_OUT, fn)
                    if os.path.isfile(cand):
                        return cand
    hits = sorted(glob.glob(os.path.join(COMFY_OUT, f"{prefix}_*.mp4")))
    return hits[-1] if hits else None


def upload(path: str) -> str:
    name = f"{uuid.uuid4().hex[:8]}_{os.path.basename(path)}"
    out = subprocess.run(["curl", "-s", "-F", f"image=@{path};filename={name}", "-F", "overwrite=true",
                          COMFY + "/upload/image"], capture_output=True, text=True, check=True).stdout
    return json.loads(out)["name"]


def queue(wf: dict) -> dict:
    req = urllib.request.Request(COMFY + "/prompt", data=json.dumps({"prompt": wf, "client_id": str(uuid.uuid4())}).encode(),
                                 headers={"Content-Type": "application/json"})
    try:
        pid = json.load(urllib.request.urlopen(req))["prompt_id"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(e.read().decode()[:3000])
    t0 = time.time()
    while True:
        with urllib.request.urlopen(f"{COMFY}/history/{pid}") as r:
            h = json.load(r)
        if pid in h:
            st = h[pid].get("status", {})
            if st.get("status_str") == "error":
                raise RuntimeError(json.dumps(st.get("messages", [])[-1:], ensure_ascii=False)[:3000])
            print(f"  xong sau {time.time() - t0:.0f}s", flush=True)
            return h[pid]
        time.sleep(5)


def frames_of(prefix: str) -> list[str]:
    return sorted(glob.glob(os.path.join(COMFY_OUT, f"{prefix}_*.png")))


def wan_segment(image_name: str, prompt: str, w: int, h: int, frames: int, seed: int, steps: int, prefix: str) -> dict:
    return {
        "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_ti2v_5B_fp16.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_int8_convrot.safetensors", "type": "wan", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "wan2.2_vae.safetensors"}},
        "4": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["1", 0], "shift": 8.0}},
        "5": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "6": {"class_type": "CLIPTextEncode", "inputs": {"text": WAN_NEG, "clip": ["2", 0]}},
        "7": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "8": {"class_type": "ImageScale", "inputs": {"image": ["7", 0], "upscale_method": "lanczos", "width": w, "height": h, "crop": "center"}},
        "9": {"class_type": "Wan22ImageToVideoLatent",
              "inputs": {"vae": ["3", 0], "width": w, "height": h, "length": frames, "batch_size": 1, "start_image": ["8", 0]}},
        "10": {"class_type": "KSampler",
               "inputs": {"model": ["4", 0], "seed": seed, "steps": steps, "cfg": 5.0, "sampler_name": "uni_pc",
                          "scheduler": "simple", "positive": ["5", 0], "negative": ["6", 0],
                          "latent_image": ["9", 0], "denoise": 1.0}},
        "11": {"class_type": "VAEDecodeTiled",
               "inputs": {"samples": ["10", 0], "vae": ["3", 0], "tile_size": 512, "overlap": 64,
                          "temporal_size": 64, "temporal_overlap": 8}},
        "12": {"class_type": "SaveImage", "inputs": {"images": ["11", 0], "filename_prefix": prefix}},
    }


def framepack(image_name: str, prompt: str, seconds: float, seed: int, steps: int, prefix: str) -> dict:
    return {
        "1": {"class_type": "VAELoader", "inputs": {"vae_name": "hunyuan_video_vae_bf16.safetensors"}},
        "2": {"class_type": "DualCLIPLoader",
              "inputs": {"clip_name1": "clip_l.safetensors", "clip_name2": "llava_llama3_fp8_scaled.safetensors",
                         "type": "hunyuan_video", "device": "default"}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
        "4": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["3", 0]}},
        "5": {"class_type": "CLIPVisionLoader", "inputs": {"clip_name": "sigclip_vision_patch14_384.safetensors"}},
        "6": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "7": {"class_type": "FramePackFindNearestBucket", "inputs": {"image": ["6", 0], "base_resolution": 640}},
        "8": {"class_type": "ImageScale",
              "inputs": {"image": ["6", 0], "upscale_method": "lanczos", "width": ["7", 0], "height": ["7", 1], "crop": "center"}},
        "9": {"class_type": "CLIPVisionEncode", "inputs": {"clip_vision": ["5", 0], "image": ["8", 0], "crop": "center"}},
        "10": {"class_type": "VAEEncode", "inputs": {"pixels": ["8", 0], "vae": ["1", 0]}},
        "11": {"class_type": "LoadFramePackModel",
               "inputs": {"model": "FramePackI2V_HY_fp8_e4m3fn.safetensors", "base_precision": "bf16",
                          "quantization": "fp8_e4m3fn", "load_device": "offload_device", "attention_mode": "sdpa"}},
        "12": {"class_type": "FramePackSampler",
               "inputs": {"model": ["11", 0], "positive": ["3", 0], "negative": ["4", 0], "start_latent": ["10", 0],
                          "image_embeds": ["9", 0], "steps": steps, "use_teacache": True, "teacache_rel_l1_thresh": 0.15,
                          "cfg": 1.0, "guidance_scale": 10.0, "shift": 0.0, "seed": seed, "latent_window_size": 9,
                          "total_second_length": seconds, "gpu_memory_preservation": 6.0, "sampler": "unipc_bh1"}},
        "13": {"class_type": "VAEDecodeTiled",
               "inputs": {"samples": ["12", 0], "vae": ["1", 0], "tile_size": 256, "overlap": 64,
                          "temporal_size": 64, "temporal_overlap": 8}},
        "14": {"class_type": "SaveImage", "inputs": {"images": ["13", 0], "filename_prefix": prefix}},
    }


def to_mp4(frame_files: list[str], fps: float, out: str, encoder: str = "auto") -> None:
    tmp = tempfile.mkdtemp()
    for i, f in enumerate(frame_files):
        shutil.copy(f, os.path.join(tmp, f"{i:05d}.png"))
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-framerate", str(fps), "-i", os.path.join(tmp, "%05d.png"),
                    *video_codec_args(encoder, crf=18), "-movflags", "+faststart", out], check=True)
    shutil.rmtree(tmp)
    print(f"-> {out} ({len(frame_files)} frames @ {fps} fps)")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("engine", choices=["wan", "framepack"])
    ap.add_argument("--image", required=True)
    ap.add_argument("--prompt-file", required=True, help="wan: mỗi đoạn 5 s một dòng; framepack: dòng đầu")
    ap.add_argument("--seconds", type=float, default=10)
    ap.add_argument("--w", type=int, default=544)
    ap.add_argument("--h", type=int, default=960)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--steps", type=int, default=0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    lines = [l.strip() for l in open(a.prompt_file, encoding="utf-8") if l.strip()]
    tag = uuid.uuid4().hex[:6]
    t0 = time.time()

    if a.engine == "framepack":
        prefix = f"fp_{tag}"
        print(f"FramePack {a.seconds}s ...", flush=True)
        queue(framepack(upload(a.image), lines[0], a.seconds, a.seed, a.steps or 25, prefix))
        to_mp4(frames_of(prefix), 30, a.out)
    else:
        # Wan 2.2 5B: 24 fps, mỗi đoạn 121 frame (~5 s); đoạn sau bắt đầu từ frame cuối của đoạn trước.
        segs = max(1, round(a.seconds / 5))
        start, all_frames = a.image, []
        for s in range(segs):
            prefix = f"wan_{tag}_{s}"
            print(f"Wan đoạn {s + 1}/{segs} ...", flush=True)
            queue(wan_segment(upload(start), lines[min(s, len(lines) - 1)], a.w, a.h, 121, a.seed + s, a.steps or 20, prefix))
            fr = frames_of(prefix)
            all_frames += fr if s == 0 else fr[1:]  # bỏ frame trùng ở mối nối
            start = fr[-1]
        to_mp4(all_frames, 24, a.out)
    print(f"Tổng thời gian: {(time.time() - t0) / 60:.1f} phút")


if __name__ == "__main__":
    main()
