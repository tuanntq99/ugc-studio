"""Ảnh + file giọng -> video người nói (InfiniteTalk, Wan 2.1 I2V 14B, native ComfyUI).

Chạy hoàn toàn trên máy. Mỗi cửa sổ 81 khung (25 fps); cửa sổ sau nối từ 9 khung cuối của cửa sổ trước.
Ví dụ:
  python gen_talk.py --image start.jpg --audio line.wav --prompt "A woman talks to the camera" --out out.mp4
"""
import argparse
import math
import os
import subprocess
import tempfile
import time

from gen_video import COMFY_OUT, WAN_NEG, comfy_supports_save_video, frames_of, queue, saved_video_from_history, to_mp4, upload
from video_enc import video_codec_args

TALK_NEG = WAN_NEG + ", morphing product, melting object, changing label, jump cut, scene cut, sudden camera switch, split screen"

FPS = 25
WIN = 81
MOTION = 9
# 25->24 fps (nhịp phim/điện thoại), nâng 720p, giảm bão hòa ~13% (đo: InfiniteTalk 46 so với Veo 40), hạt nhẹ
PHONE_LOOK = ("fps=24,scale=720:1280:flags=lanczos,eq=saturation=0.87,"
              "unsharp=5:5:0.4:5:5:0,noise=alls=3:allf=t")


def duration(path: str) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                                capture_output=True, text=True, check=True).stdout)


def speech_span(path: str, dur: float, lead: float = 0.2, tail: float = 0.3) -> tuple[float, float]:
    """Mốc đầu/cuối của lời (silencedetect -40 dB, lặng >= 0,25 s), nới thêm lead/tail."""
    log = subprocess.run(["ffmpeg", "-hide_banner", "-i", path, "-af", "silencedetect=noise=-40dB:d=0.25", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    starts = [float(x.split("silence_start: ")[1].split()[0]) for x in log.splitlines() if "silence_start: " in x]
    ends = [float(x.split("silence_end: ")[1].split()[0]) for x in log.splitlines() if "silence_end: " in x]
    lead_silence = bool(starts) and starts[0] <= 0.01 and bool(ends)
    first = ends[0] if lead_silence else 0.0
    # lặng ở cuối: đoạn lặng cuối cùng chưa đóng, hoặc đóng ngay ở cuối file
    tail_silence = bool(starts) and (len(starts) > len(ends) or ends[-1] >= dur - 0.05) and starts[-1] > first
    last = starts[-1] if tail_silence else dur
    return max(0.0, first - lead), min(dur, last + tail)


def trim(path: str, start: float, end: float) -> str:
    out = os.path.join(tempfile.gettempdir(), f"trim_{int(time.time() * 1000)}_{os.path.basename(path)}")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", path, out], check=True)
    return out


def build(image: str, audio: str, prompt: str, w: int, h: int, windows: int, seed: int, steps: int, prefix: str,
          audio_scale: float = 1.0, direct_video: bool = False, window_prompts: list[str] | None = None) -> dict:
    clean_wps = [str(p).strip() for p in (window_prompts or []) if isinstance(p, str) and str(p).strip()]
    use_per_win = len(set(clean_wps)) > 1
    wf = {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": "Wan2_1-I2V-14B-480p_fp8_e4m3fn_scaled_KJ.safetensors", "weight_dtype": "default"}},
        "lora": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["unet", 0], "lora_name": "lightx2v_I2V_14B_480p_cfg_step_distill_rank64_bf16.safetensors", "strength_model": 1.0}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_int8_convrot.safetensors", "type": "wan", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "Wan2_1_VAE_bf16.safetensors"}},
        "patch": {"class_type": "ModelPatchLoader", "inputs": {"name": "wan2.1_infiniteTalk_single_fp16.safetensors"}},
        "aenc": {"class_type": "AudioEncoderLoader", "inputs": {"audio_encoder_name": "wav2vec2-chinese-base_fp16.safetensors"}},
        "audio": {"class_type": "LoadAudio", "inputs": {"audio": audio}},
        "aout": {"class_type": "AudioEncoderEncode", "inputs": {"audio_encoder": ["aenc", 0], "audio": ["audio", 0]}},
        "img": {"class_type": "LoadImage", "inputs": {"image": image}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": TALK_NEG}},
        "sel": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
    }
    acc = None
    for k in range(windows):
        if use_per_win:
            w_text = clean_wps[min(k, len(clean_wps) - 1)]
            wf[f"pos{k}"] = {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": w_text}}
            pos_ref = [f"pos{k}", 0]
        else:
            pos_ref = ["pos", 0]
        t = {"class_type": "WanInfiniteTalkToVideo", "inputs": {
            "mode": "single_speaker", "model": ["lora", 0], "model_patch": ["patch", 0],
            "positive": pos_ref, "negative": ["neg", 0], "vae": ["vae", 0],
            "width": w, "height": h, "length": WIN, "audio_encoder_output_1": ["aout", 0],
            "motion_frame_count": MOTION, "audio_scale": audio_scale, "start_image": ["img", 0]}}
        if acc is not None:
            t["inputs"]["previous_frames"] = acc
        wf[f"t{k}"] = t
        wf[f"g{k}"] = {"class_type": "CFGGuider", "inputs": {"model": [f"t{k}", 0], "positive": [f"t{k}", 1], "negative": [f"t{k}", 2], "cfg": 1.0}}
        wf[f"sch{k}"] = {"class_type": "BasicScheduler", "inputs": {"model": [f"t{k}", 0], "scheduler": "normal", "steps": steps, "denoise": 1.0}}
        wf[f"n{k}"] = {"class_type": "RandomNoise", "inputs": {"noise_seed": seed + k}}
        wf[f"s{k}"] = {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": [f"n{k}", 0], "guider": [f"g{k}", 0], "sampler": ["sel", 0], "sigmas": [f"sch{k}", 0], "latent_image": [f"t{k}", 3]}}
        wf[f"d{k}"] = {"class_type": "VAEDecode", "inputs": {"samples": [f"s{k}", 0], "vae": ["vae", 0]}}
        if acc is None:
            acc = [f"d{k}", 0]
        else:
            wf[f"cut{k}"] = {"class_type": "ImageFromBatch", "inputs": {"image": [f"d{k}", 0], "batch_index": MOTION, "length": WIN - MOTION}}
            wf[f"acc{k}"] = {"class_type": "ImageBatch", "inputs": {"image1": acc, "image2": [f"cut{k}", 0]}}
            acc = [f"acc{k}", 0]
    if direct_video:
        wf["vid"] = {"class_type": "CreateVideo", "inputs": {"images": acc, "fps": float(FPS)}}
        wf["save"] = {"class_type": "SaveVideo", "inputs": {"video": ["vid", 0], "filename_prefix": prefix, "format": "mp4"}}
    else:
        wf["save"] = {"class_type": "SaveImage", "inputs": {"images": acc, "filename_prefix": prefix}}
    return wf


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--audio", required=True)
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--w", type=int, default=480)
    ap.add_argument("--h", type=int, default=832)
    ap.add_argument("--steps", type=int, default=6)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--audio-scale", type=float, default=1.0, help="<1 cho khẩu hình nhẹ, bớt lố")
    ap.add_argument("--phone-look", action="store_true", help="hậu kỳ giống Veo: 24 fps, 720x1280, giảm bão hòa, hạt nhiễu")
    ap.add_argument("--mux-audio", help="track ghép vào video cuối (vd. track có tiếng phòng); --audio nên là giọng sạch cho model nghe")
    ap.add_argument("--trim-silence", action="store_true",
                    help="bỏ lặng đầu/cuối (giữ 0,2 s trước và 0,3 s sau lời) để không render cửa sổ thừa; --mux-audio cắt cùng mốc")
    ap.add_argument("--save-image", action="store_true", help="ép xuất PNG rời (tắt SaveVideo trực tiếp)")
    ap.add_argument("--encoder", default="auto", choices=["auto", "nvenc", "libx264"])
    ap.add_argument("--window-prompts", help="file JSON chứa mảng prompt cho từng cửa sổ 1-shot")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    win_prompts = None
    if a.window_prompts:
        import json as _json
        with open(a.window_prompts, encoding="utf-8") as _f:
            data = _json.load(_f)
            if isinstance(data, list):
                win_prompts = [str(x) for x in data]

    dur = duration(a.audio)
    if a.trim_silence:
        start, end = speech_span(a.audio, dur)
        print(f"Cắt lặng: giữ {start:.2f}-{end:.2f}s của {dur:.2f}s (ghép lại ở mốc {start:.2f}s)", flush=True)
        a.audio = trim(a.audio, start, end)
        if a.mux_audio:
            a.mux_audio = trim(a.mux_audio, start, end)
        dur = end - start
    need = math.ceil(dur * FPS)
    windows = 1 + max(0, math.ceil((need - WIN) / (WIN - MOTION)))
    direct = (not a.save_image) and comfy_supports_save_video()
    print(f"Giọng {dur:.2f}s = {need} khung -> {windows} cửa sổ x {WIN} khung ({'SaveVideo' if direct else 'SaveImage'})", flush=True)

    prefix = f"talk_{int(time.time())}"
    t0 = time.time()
    hist = queue(build(upload(a.image), upload(a.audio), a.prompt, a.w, a.h, windows, a.seed, a.steps, prefix,
                       a.audio_scale, direct_video=direct, window_prompts=win_prompts))
    silent = os.path.join(tempfile.gettempdir(), prefix + ".mp4")
    mp4_raw = saved_video_from_history(hist, prefix) if direct else None
    if mp4_raw:
        # Cắt đúng `need` khung từ file mp4 trực tiếp của ComfyUI
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", mp4_raw, "-frames:v", str(need),
                        *video_codec_args(a.encoder, crf=16), silent], check=True)
        n_frames = need
    else:
        frames = frames_of(prefix)[:need]
        n_frames = len(frames)
        to_mp4(frames, FPS, silent, encoder=a.encoder)
    vf = ["-c:v", "copy"]
    if a.phone_look:
        vf = ["-vf", PHONE_LOOK, *video_codec_args(a.encoder, crf=18)]
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", silent, "-i", a.mux_audio or a.audio, "-map", "0:v", "-map", "1:a",
                    *vf, "-c:a", "aac", "-b:a", "160k", "-shortest", a.out], check=True)
    print(f"-> {a.out} ({n_frames} khung @ {FPS} fps)\nTổng thời gian: {(time.time() - t0) / 60:.1f} phút", flush=True)


if __name__ == "__main__":
    main()
