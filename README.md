<p align="center">
  <img src=".github/assets/banner.svg" width="100%" alt="UGC Studio — AI-character product review videos, made on your own GPU">
</p>

<div align="center">

# UGC Studio

[![Release](https://img.shields.io/github/v/release/tuanntq99/ugc-studio?color=FF4D8D)](https://github.com/tuanntq99/ugc-studio/releases/latest)
![Platform](https://img.shields.io/badge/platform-Windows-0078D6?logo=windows&logoColor=white)
![GPU](https://img.shields.io/badge/GPU-NVIDIA%208%20GB%2B-76B900?logo=nvidia&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-FF9A3D)

**Turn product photos into short vertical review videos presented by a consistent AI character.**

A Windows desktop app that runs the whole pipeline on your own GPU: script, keyframes, lip-synced video, voice and the final 9:16 cut. You review and approve every step.

**English** · [Tiếng Việt](README.vi.md)

[Download](#download) · [Features](#features) · [Requirements](#requirements) · [How it works](#how-it-works) · [FAQ](#troubleshooting)

</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/hero-dark.png">
    <img src=".github/assets/hero-light.png" width="100%" alt="The Render step of UGC Studio: a finished 9:16 video of the AI presenter holding the product, pacing options and the TikTok Shop policy panel">
  </picture>
</p>

> [!IMPORTANT]
> **Responsible use.** UGC Studio makes videos with AI-generated people and voices. Use only characters you created or real people who agreed in writing, label the result as AI-generated when you post it (the app reminds you), and never use it to impersonate anyone or mislead buyers. [More below](#responsible-use).

## Why

- Product review videos sell, but filming a presenter for every product takes time and money.
- Cloud video generators charge per clip, change the face from shot to shot and upload your product photos to someone else's server.
- UGC Studio keeps one AI presenter consistent across every video, runs the models locally and asks you to approve each step, so nothing is posted that you haven't checked.

## Download

| Platform | File | Notes |
|---|---|---|
| Windows 10/11, 64-bit | [`UGC.Studio.exe`](https://github.com/tuanntq99/ugc-studio/releases/latest) (about 20 MB) | One file, no admin rights needed. A `.sha256` checksum is attached to each release. |

1. Download `UGC.Studio.exe` from [Releases](https://github.com/tuanntq99/ugc-studio/releases/latest) and put it anywhere. You can rename it to `UGC Studio.exe`.
2. The exe is not code-signed yet, so Windows SmartScreen may warn you. Click **More info → Run anyway**.
3. On first launch, **First-run setup** checks your machine, suggests where to install things, shows the licenses and then downloads what is missing: Python environments, ffmpeg, ComfyUI and the models. Expect up to about 75 GB on a clean machine, and much less if you already have ComfyUI and the models.

To check the download in PowerShell:

```powershell
Get-FileHash ".\UGC.Studio.exe" -Algorithm SHA256
```

## Requirements

| | Requirement | Notes |
|---|---|---|
| OS | Windows 10/11, 64-bit | |
| GPU | NVIDIA, at least 8 GB VRAM | Tested on an RTX 3070 Ti 8 GB |
| Driver | 570.65 or newer (CUDA 12.8) | |
| RAM | 32 GB recommended | Each render loads 20–30 GB of models |
| Disk | About 90 GB free | Models 62 GB, runtime 11 GB, data 5 GB, temp 10 GB. Put models on an NVMe/SSD: on an HDD, loading can take minutes |
| AI script | Claude Code CLI signed in, **or** an Anthropic API key | |

The setup screen warns you (yellow) or blocks you (red) when the GPU, driver, RAM or disks fall short. It also warns when drive C would have less than 40 GB free after installing.

## Features

### Five guided steps

- **① Product:** drop in up to 10 photos or paste a product link. Claude suggests matching products, and you choose.
- **② Assets and details:** clean product cut-outs and the facts the script may use.
- **③ Story angle:** Claude writes several angles and a shot-by-shot storyboard. You edit the lines and the mood of each shot.
- **④ Keyframes:** one image per pose of your character holding the real product. Generate candidates and lock the ones you like.
- **⑤ Render:** lip-synced clips, the voice and the final 9:16 MP4. Change the pacing (Normal, Tight, Fast) with a quick re-assembly, no re-render.

<table>
  <tr>
    <td width="50%"><img src=".github/assets/keyframes.png" width="100%" alt="Step 4: a list of character poses with locked keyframes, each used in specific shots"></td>
    <td width="50%"><img src=".github/assets/voice.png" width="100%" alt="Characters and voice screen: locked voice, voice styles Lively, Compact and By emotion, emotion sample lines and a speed slider"></td>
  </tr>
  <tr>
    <td align="center"><sub>④ Keyframes: one locked frame per pose</sub></td>
    <td align="center"><sub>Characters &amp; voice: styles, emotion samples, speed</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src=".github/assets/setup.png" width="100%" alt="First-run setup: GPU, RAM and disk checks, and a list of components already on the machine marked Reuse"></td>
    <td width="50%"><img src=".github/assets/home-dark.png" width="100%" alt="Home screen in dark theme with recent videos, running jobs and a quick-start card"></td>
  </tr>
  <tr>
    <td align="center"><sub>First-run setup reuses what you already have</sub></td>
    <td align="center"><sub>Light and dark themes</sub></td>
  </tr>
</table>

### Characters and voice

- **Voice library:** import a sample file or record from your microphone (a consent note is required), try a sentence, then **Lock** it as the character's voice. Every change keeps a history, so you can go back.
- **Voice styles:** *Lively*, *Compact* or *By emotion*, where each line follows a sample for its mood (question, excited, soft, closing). Speed is adjustable from 1.00× to 1.30×.

### TikTok Shop policy check

- Script rules are checked before rendering, Claude compares video frames with your real product photos, and a short self-check list covers the rest. Each video ends up as *Passed*, *Not passed* or *Not checked*.
- You choose per video whether to check it. The check is a helper, not a guarantee of approval.

### Runs well on one GPU

- **Machine check and model manager:** see what your GPU can run, then download or remove models to free space.
- **Resource light:** ComfyUI unloads its models after 15 idle minutes and shuts down after 20. Both are adjustable.
- **Claude, your way:** use your Claude Code CLI login or an Anthropic API key. The key is encrypted with Windows DPAPI and never written to logs or settings files.

## How it works

```mermaid
flowchart LR
    A[Product photos / link] --> B[Claude: product facts,<br/>angles, storyboard]
    B --> C[ComfyUI: keyframes<br/>Qwen-Image-Edit]
    B --> V[VoxCPM2: voice lines<br/>+ Whisper check]
    C --> D[ComfyUI: lip-synced clips<br/>Wan 2.1 + InfiniteTalk]
    V --> D
    D --> E[ffmpeg: pacing, crossfades,<br/>9:16 MP4]
    E --> F[Policy check<br/>TikTok Shop]
```

- The app is a pywebview window (WebView2) over a Python core. The UI is plain JavaScript with no build step.
- Rendering runs as separate pipeline scripts in their own Python environments and talks to ComfyUI on `127.0.0.1`. The app itself opens no network port.
- Photos are copied to a temp folder under neutral names before they are sent to Claude, so your file names and paths stay private.
- Paths come from environment variables, then `%LOCALAPPDATA%\UGCStudio\install.json`, then defaults. Nothing is written to `Program Files` or the registry.

## Models and licenses

First-run setup downloads these only after you accept their licenses.

| Model | Used for | License |
|---|---|---|
| Qwen-Image-Edit-2511 (int8) + Lightning | Keyframes with the real product | Apache-2.0 |
| Wan 2.1 I2V 14B (fp8) + lightx2v | Image-to-video | Apache-2.0 |
| InfiniteTalk + wav2vec2 (Chinese base) | Lip sync | Apache-2.0 / MIT |
| [VoxCPM2](https://huggingface.co/openbmb/VoxCPM2) | Voice | Apache-2.0 |
| [faster-whisper small](https://huggingface.co/Systran/faster-whisper-small) | Checking spoken lines | MIT |
| [OWLv2](https://huggingface.co/google/owlv2-base-patch16-ensemble) | Finding the product in photos | Apache-2.0 |
| YuNet + SFace | Face consistency check | MIT / Apache-2.0 |
| *Optional:* Z-Image Turbo, faster-whisper large-v3 | Text-to-image, more accurate transcription | Apache-2.0 / MIT |

Third-party tools: [ComfyUI](https://github.com/comfyanonymous/ComfyUI) (GPL-3.0, pinned to a tested commit), [ffmpeg](https://ffmpeg.org/) and [uv](https://github.com/astral-sh/uv). Claude is used under [Anthropic's terms](https://www.anthropic.com/legal). Non-commercial models such as OmniVoice (CC-BY-NC) are blocked in the app.

## Responsible use

- **Consent:** only use faces and voices that are yours, that you created, or that you have written permission to use. Adding a voice sample requires a consent note, and voices cloned from other apps' design presets are blocked.
- **Label it:** turn on your platform's "AI-generated content" label when you post. The Render step reminds you.
- **Be honest:** don't make claims the product can't back up, and don't present the AI character as a real customer.
- You are responsible for what you make and publish with UGC Studio.

## Troubleshooting

<details>
<summary><b>Windows SmartScreen blocks the exe</b></summary>

The build is not code-signed yet. Click **More info → Run anyway**. You can compare the file with the `.sha256` from the release first.
</details>

<details>
<summary><b>Setup stopped halfway (closed the app, lost Wi-Fi)</b></summary>

Open the app again. It returns to setup and resumes from the partly downloaded file. Finished rows are not downloaded again. A failed row has a **Retry** button.
</details>

<details>
<summary><b>My own ComfyUI is "too old" or "missing nodes"</b></summary>

The app never changes a ComfyUI it didn't install. Update it yourself (the setup screen links instructions), or choose **Install a separate copy for the app**.
</details>

<details>
<summary><b>Render fails with "model not found" while using my own ComfyUI</b></summary>

ComfyUI only sees model folders listed in its `extra_model_paths.yaml`. Open **Machine check → First-run setup** and tick the consent box in step 2, and the app adds a `ugc_studio:` entry (with a `.bak` backup).
</details>

<details>
<summary><b>"Claude not found"</b></summary>

Run `claude auth login` in a terminal, or switch to an API key in **Settings → Claude**.
</details>

<details>
<summary><b>The finished video doesn't play inside the app</b></summary>

WebView2 blocks local `file://` video. Use **Open in player** or **Open folder** on the Render step.
</details>

Logs are in `logs\app.log` and `logs\install-*.log` under `%LOCALAPPDATA%\UGCStudio` (or the repo folder when running from source). A render's log is `run.log` in its video folder.

## Development

<details>
<summary><b>Run from source</b></summary>

Requires Windows and Python 3.11.

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m ugc_studio.app
```

Build the one-file exe:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1   # → dist\UGC Studio.exe
```

Pushing a `v*` tag runs `.github/workflows/release.yml`, which builds the exe, checks the size limit and attaches the exe and its SHA-256 to a GitHub release.
</details>

```text
ugc_studio/   Python core: api.py (UI bridge), jobs, render, setup_detect/setup_runner, policy, voices, models
ui/           Plain-JS UI: index.html, router.js, screens/, lib/
pipeline/     Render scripts run in their own venvs (ComfyUI workflows, voice, assembly)
packaging/    PyInstaller spec and build script
```

Your data lives outside the code, under the data folder you choose: `products/<id>/`, `videos/<id>/`, `chars/<id>/`. Every overwrite leaves a `.bak` copy next to the file.

| Layer | Tech |
|---|---|
| Desktop shell | pywebview (WebView2), PyInstaller one-file |
| UI | Vanilla JS modules, CSS themes (light and dark) |
| Core | Python 3.11, stdlib-first |
| AI script | Claude Code CLI or Anthropic API |
| Image and video | ComfyUI, Qwen-Image-Edit, Wan 2.1, InfiniteTalk |
| Voice | VoxCPM2, faster-whisper |
| Assembly | ffmpeg |
| Installer | uv, pinned requirements, allow-listed download hosts |

## Star history

If UGC Studio saves you a shoot, a ⭐ helps other people find it.

[![Star history chart](https://api.star-history.com/svg?repos=tuanntq99/ugc-studio&type=Date)](https://star-history.com/#tuanntq99/ugc-studio&Date)

## License

The UGC Studio source code is released under the [MIT License](LICENSE). Models and third-party tools keep their own licenses (see [Models and licenses](#models-and-licenses)).
