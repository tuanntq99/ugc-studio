"""Ảnh khung đầu + prompt chuyển động -> cảnh hành động không lời (voice-over đè sau).

Cùng model với cảnh nói (Wan 2.1 I2V 14B fp8 + lightx2v, 4 bước, cfg 1) nhưng không có bản vá InfiniteTalk.
Wan 2.1 sinh ở 16 fps: 81 khung = 5,06 s. Sau đó nội suy lên --fps (mặc định 25, khớp cảnh talk).
ComfyUI phải chạy với --use-sage-attention --fast fp16_accumulation (xem local-pipeline.md).

  python gen_action.py --image start.jpg --prompt "She raises the bottle toward the camera" --seconds 3 --out act.mp4
"""
import argparse
import math
import os
import subprocess
import tempfile
import time

from gen_video import WAN_NEG, comfy_supports_save_video, frames_of, queue, saved_video_from_history, to_mp4, upload
from interp import MODES as INTERP_MODES, interpolate_video
from video_enc import video_codec_args

GEN_FPS = 16
MAX_FRAMES = 81
ACTION_NEG = WAN_NEG + ", talking, open mouth speaking, lip movement, morphing product, melting bottle, changing label"
# nội suy chuyển động bằng ffmpeg (bù chuyển động theo khối); giữ lại cho --interp minterpolate
INTERP = "minterpolate=fps={fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1"


def build(image: str, prompt: str, w: int, h: int, frames: int, seed: int, steps: int, prefix: str,
          direct_video: bool = False) -> dict:
    save_nodes = (
        {
            "vid": {"class_type": "CreateVideo", "inputs": {"images": ["dec", 0], "fps": float(GEN_FPS)}},
            "save": {"class_type": "SaveVideo", "inputs": {"video": ["vid", 0], "filename_prefix": prefix, "format": "mp4"}},
        }
        if direct_video
        else {"save": {"class_type": "SaveImage", "inputs": {"images": ["dec", 0], "filename_prefix": prefix}}}
    )
    return {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": "Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors", "weight_dtype": "default"}},
        "lora": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["unet", 0], "lora_name": "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors", "strength_model": 1.0}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_int8_convrot.safetensors", "type": "wan", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "Wan2_1_VAE_bf16.safetensors"}},
        "img": {"class_type": "LoadImage", "inputs": {"image": image}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": ACTION_NEG}},
        "i2v": {"class_type": "WanImageToVideo", "inputs": {
            "positive": ["pos", 0], "negative": ["neg", 0], "vae": ["vae", 0], "start_image": ["img", 0],
            "width": w, "height": h, "length": frames, "batch_size": 1}},
        "ks": {"class_type": "KSampler", "inputs": {
            "model": ["lora", 0], "positive": ["i2v", 0], "negative": ["i2v", 1], "latent_image": ["i2v", 2],
            "seed": seed, "steps": steps, "cfg": 1.0, "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0}},
        "dec": {"class_type": "VAEDecode", "inputs": {"samples": ["ks", 0], "vae": ["vae", 0]}},
        **save_nodes,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True, help="khung đầu (đã có nhân vật + sản phẩm)")
    ap.add_argument("--prompt", required=True, help="mô tả chuyển động, tiếng Anh")
    ap.add_argument("--seconds", type=float, default=3.0, help="độ dài cảnh, tối đa ~5 s (81 khung @16 fps)")
    ap.add_argument("--w", type=int, default=480)
    ap.add_argument("--h", type=int, default=832)
    ap.add_argument("--steps", type=int, default=4)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--fps", type=int, default=25, help="fps sau nội suy; 0 = giữ 16 fps")
    ap.add_argument("--interp", default="auto", choices=list(INTERP_MODES), help="nội suy khung: auto (RIFE GPU -> ffmpeg nhanh) | rife | ffmpeg_fast | minterpolate")
    ap.add_argument("--encoder", default="auto", choices=["auto", "nvenc", "libx264"])
    ap.add_argument("--save-image", action="store_true", help="ép xuất PNG rời (tắt SaveVideo trực tiếp)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    # Wan cần số khung dạng 4k+1; lấy dư rồi cắt đúng độ dài
    need = min(MAX_FRAMES, math.ceil(a.seconds * GEN_FPS) + 1)
    frames = min(MAX_FRAMES, 4 * math.ceil((need - 1) / 4) + 1)
    direct = (not a.save_image) and comfy_supports_save_video()
    print(f"Cảnh {a.seconds:.1f}s -> {frames} khung @ {GEN_FPS} fps ({'SaveVideo' if direct else 'SaveImage'}, interp={a.interp})", flush=True)

    prefix = f"action_{int(time.time())}"
    t0 = time.time()
    hist = queue(build(upload(a.image), a.prompt, a.w, a.h, frames, a.seed, a.steps, prefix, direct_video=direct))
    raw = os.path.join(tempfile.gettempdir(), prefix + "_16fps.mp4")
    mp4_raw = saved_video_from_history(hist, prefix) if direct else None
    if mp4_raw:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mp4_raw, "-frames:v", str(need),
                        *video_codec_args(a.encoder, crf=16), raw], check=True)
    else:
        to_mp4(frames_of(prefix)[:need], GEN_FPS, raw, encoder=a.encoder)
    if a.fps:
        used_interp = interpolate_video(raw, a.out, a.fps, a.seconds, mode=a.interp, encoder=a.encoder)
        print(f"Nội suy: {used_interp}", flush=True)
    else:
        os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
        os.replace(raw, a.out)
    print(f"-> {a.out}\nTổng thời gian: {(time.time() - t0) / 60:.1f} phút", flush=True)


if __name__ == "__main__":
    main()
