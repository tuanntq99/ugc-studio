<p align="center">
  <img src=".github/assets/banner.svg" width="100%" alt="UGC Studio — video review sản phẩm bằng nhân vật AI, chạy trên GPU của bạn">
</p>

<div align="center">

# UGC Studio

[![Release](https://img.shields.io/github/v/release/tuanntq99/ugc-studio?color=FF4D8D)](https://github.com/tuanntq99/ugc-studio/releases/latest)
![Platform](https://img.shields.io/badge/platform-Windows-0078D6?logo=windows&logoColor=white)
![GPU](https://img.shields.io/badge/GPU-NVIDIA%208%20GB%2B-76B900?logo=nvidia&logoColor=white)
![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![License](https://img.shields.io/badge/license-MIT-FF9A3D)

**Từ ảnh sản phẩm ra video review dọc, do một nhân vật AI cố định dẫn.**

App Windows chạy trọn quy trình trên GPU của chính bạn: kịch bản, ảnh khung, video khớp môi, giọng đọc và bản dựng 9:16 cuối cùng. Bước nào bạn cũng xem và duyệt trước khi đi tiếp.

[English](README.md) · **Tiếng Việt**

[Tải về](#tải-về) · [Tính năng](#tính-năng) · [Yêu cầu máy](#yêu-cầu-máy) · [Cách hoạt động](#cách-hoạt-động) · [Hỏi đáp](#xử-lý-sự-cố)

</div>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/assets/hero-dark.png">
    <img src=".github/assets/hero-light.png" width="100%" alt="Bước Render của UGC Studio: video 9:16 đã xong với người dẫn AI cầm sản phẩm, lựa chọn nhịp ghép và khối kiểm policy TikTok Shop">
  </picture>
</p>

> [!IMPORTANT]
> **Dùng có trách nhiệm.** UGC Studio làm video bằng người và giọng do AI tạo. Chỉ dùng nhân vật bạn tự tạo hoặc người thật đã đồng ý bằng văn bản. Khi đăng, bật nhãn "nội dung do AI tạo" (app sẽ nhắc). Không dùng để giả mạo ai hay đánh lừa người mua. [Xem thêm bên dưới](#dùng-có-trách-nhiệm).

## Vì sao có app này

- Video review bán hàng tốt, nhưng thuê người quay cho từng sản phẩm thì tốn thời gian và tiền.
- Dịch vụ tạo video trên mạng tính tiền theo clip, mặt nhân vật đổi qua từng cảnh, và ảnh sản phẩm của bạn phải tải lên máy chủ của người khác.
- UGC Studio giữ một người dẫn AI nhất quán qua mọi video, chạy model ngay trên máy và bắt bạn duyệt từng bước, nên không có gì được đăng mà bạn chưa xem.

## Tải về

| Nền tảng | File | Ghi chú |
|---|---|---|
| Windows 10/11, 64-bit | [`UGC.Studio.exe`](https://github.com/tuanntq99/ugc-studio/releases/latest) (khoảng 20 MB) | Một file duy nhất, không cần quyền admin. Mỗi bản phát hành có kèm file kiểm tra `.sha256`. |

1. Tải `UGC.Studio.exe` ở mục [Releases](https://github.com/tuanntq99/ugc-studio/releases/latest), để ở đâu cũng được. Có thể đổi tên thành `UGC Studio.exe`.
2. Exe chưa được ký số nên Windows SmartScreen có thể cảnh báo. Bấm **More info → Run anyway**.
3. Lần mở đầu, màn **Cài đặt lần đầu** kiểm máy, gợi ý nên cài vào ổ nào, cho xem giấy phép rồi tải những gì còn thiếu: môi trường Python, ffmpeg, ComfyUI và các model. Máy trống cần tải tới khoảng 75 GB. Máy đã có sẵn ComfyUI và model thì ít hơn nhiều.

Kiểm tra file tải về bằng PowerShell:

```powershell
Get-FileHash ".\UGC.Studio.exe" -Algorithm SHA256
```

## Yêu cầu máy

| | Yêu cầu | Ghi chú |
|---|---|---|
| Hệ điều hành | Windows 10/11, 64-bit | |
| GPU | NVIDIA, tối thiểu 8 GB VRAM | Đã chạy thử trên RTX 3070 Ti 8 GB |
| Driver | Bản 570.65 trở lên (CUDA 12.8) | |
| RAM | Khuyến nghị 32 GB | Mỗi lần render nạp 20–30 GB model |
| Ổ đĩa | Trống khoảng 90 GB | Model 62 GB, runtime 11 GB, dữ liệu 5 GB, thư mục tạm 10 GB. Nên để model trên NVMe/SSD: ổ HDD có thể mất vài phút mới nạp xong |
| Viết kịch bản | Claude Code CLI đã đăng nhập, **hoặc** API key Anthropic | |

Màn cài đặt báo vàng (cảnh báo) hoặc đỏ (chặn) khi GPU, driver, RAM hay ổ đĩa không đủ. App cũng cảnh báo nếu cài xong ổ C còn dưới 40 GB.

## Tính năng

### Năm bước có hướng dẫn

- **① Sản phẩm:** kéo vào tối đa 10 ảnh hoặc dán link sản phẩm. Claude gợi ý sản phẩm khớp, bạn là người chọn.
- **② Asset và thông tin:** ảnh sản phẩm đã tách nền và các thông tin kịch bản được phép dùng.
- **③ Hướng kể:** Claude viết vài hướng kể và storyboard từng cảnh. Bạn sửa lời thoại và cảm xúc của từng cảnh.
- **④ Ghép ảnh:** mỗi tư thế một ảnh khung, nhân vật cầm đúng sản phẩm thật. Tạo vài ứng viên rồi chốt tấm ưng ý.
- **⑤ Render:** các đoạn video khớp môi, giọng đọc và file MP4 9:16 cuối cùng. Đổi nhịp ghép (Vừa, Gọn, Dồn dập) chỉ mất vài giây ráp lại, không phải render lại.

<table>
  <tr>
    <td width="50%"><img src=".github/assets/keyframes.png" width="100%" alt="Bước 4: danh sách tư thế của nhân vật với ảnh khung đã chốt, mỗi tư thế dùng ở các cảnh nhất định"></td>
    <td width="50%"><img src=".github/assets/voice.png" width="100%" alt="Màn Nhân vật & Giọng: giọng đang khóa, kiểu giọng Sống, Gọn, Theo cảm xúc, các câu mẫu cảm xúc và thanh chỉnh tốc độ"></td>
  </tr>
  <tr>
    <td align="center"><sub>④ Ghép ảnh: mỗi tư thế một khung đã chốt</sub></td>
    <td align="center"><sub>Nhân vật &amp; Giọng: kiểu giọng, câu mẫu cảm xúc, tốc độ</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src=".github/assets/setup.png" width="100%" alt="Cài đặt lần đầu: kiểm GPU, RAM, ổ đĩa và danh sách thành phần đã có trên máy được đánh dấu Dùng lại"></td>
    <td width="50%"><img src=".github/assets/home-dark.png" width="100%" alt="Trang chủ ở giao diện tối với video gần đây, việc đang chạy và thẻ bắt đầu nhanh"></td>
  </tr>
  <tr>
    <td align="center"><sub>Cài đặt lần đầu dùng lại những gì máy đã có</sub></td>
    <td align="center"><sub>Giao diện sáng và tối</sub></td>
  </tr>
</table>

### Nhân vật và giọng

- **Thư viện giọng:** nhập file mẫu hoặc thu bằng micro (bắt buộc ghi căn cứ đồng ý), đọc thử một câu rồi **Khóa** làm giọng của nhân vật. Mỗi lần đổi đều lưu lịch sử nên quay lại giọng cũ được.
- **Kiểu giọng:** *Sống*, *Gọn* hoặc *Theo cảm xúc*. Với kiểu cuối, mỗi câu đọc theo câu mẫu đúng cảm xúc của nó (hỏi, hào hứng, nhỏ nhẹ, chốt). Tốc độ chỉnh được từ 1,00× tới 1,30×.

### Kiểm policy TikTok Shop

- Luật kịch bản được kiểm trước khi render. Claude soi các khung hình so với ảnh sản phẩm thật, và một danh sách tự xác nhận ngắn lo phần còn lại. Mỗi video có trạng thái *Đạt*, *Chưa đạt* hoặc *Chưa kiểm*.
- Bạn chọn có kiểm từng video hay không. Đây là công cụ hỗ trợ, không bảo đảm video được duyệt.

### Chạy gọn trên một GPU

- **Kiểm tra máy và quản lý model:** xem GPU của bạn chạy được gì, tải hoặc gỡ model để lấy lại dung lượng.
- **Tiết kiệm tài nguyên:** ComfyUI rảnh 15 phút thì tự dỡ model, 20 phút thì tự tắt. Cả hai mốc đều chỉnh được.
- **Claude theo cách của bạn:** dùng đăng nhập Claude Code CLI hoặc API key Anthropic. Key được mã hóa bằng DPAPI của Windows, không bao giờ ghi vào log hay file cài đặt.

## Cách hoạt động

```mermaid
flowchart LR
    A[Ảnh / link sản phẩm] --> B[Claude: thông tin sản phẩm,<br/>hướng kể, storyboard]
    B --> C[ComfyUI: ảnh khung<br/>Qwen-Image-Edit]
    B --> V[VoxCPM2: giọng đọc<br/>+ Whisper kiểm lời]
    C --> D[ComfyUI: video khớp môi<br/>Wan 2.1 + InfiniteTalk]
    V --> D
    D --> E[ffmpeg: nhịp ghép, chuyển cảnh,<br/>MP4 9:16]
    E --> F[Kiểm policy<br/>TikTok Shop]
```

- App là cửa sổ pywebview (WebView2) bọc lõi Python. Giao diện viết bằng JavaScript thuần, không cần bước build.
- Phần render chạy bằng các script pipeline riêng trong môi trường Python riêng, nói chuyện với ComfyUI qua `127.0.0.1`. Bản thân app không mở cổng mạng nào.
- Ảnh được chép sang thư mục tạm với tên trung tính rồi mới gửi cho Claude, nên tên file và đường dẫn của bạn không lộ ra.
- Đường dẫn lấy theo thứ tự: biến môi trường, rồi `%LOCALAPPDATA%\UGCStudio\install.json`, rồi mặc định. App không ghi gì vào `Program Files` hay registry.

## Model và giấy phép

Màn cài đặt lần đầu chỉ tải các model này sau khi bạn đồng ý giấy phép của chúng.

| Model | Dùng để | Giấy phép |
|---|---|---|
| Qwen-Image-Edit-2511 (int8) + Lightning | Ảnh khung có sản phẩm thật | Apache-2.0 |
| Wan 2.1 I2V 14B (fp8) + lightx2v | Biến ảnh thành video | Apache-2.0 |
| InfiniteTalk + wav2vec2 (Chinese base) | Khớp môi | Apache-2.0 / MIT |
| [VoxCPM2](https://huggingface.co/openbmb/VoxCPM2) | Giọng đọc | Apache-2.0 |
| [faster-whisper small](https://huggingface.co/Systran/faster-whisper-small) | Kiểm lời đọc | MIT |
| [OWLv2](https://huggingface.co/google/owlv2-base-patch16-ensemble) | Tìm sản phẩm trong ảnh | Apache-2.0 |
| YuNet + SFace | Kiểm mặt nhân vật nhất quán | MIT / Apache-2.0 |
| *Tùy chọn:* Z-Image Turbo, faster-whisper large-v3 | Tạo ảnh từ chữ, chép lời chính xác hơn | Apache-2.0 / MIT |

Công cụ bên thứ ba: [ComfyUI](https://github.com/comfyanonymous/ComfyUI) (GPL-3.0, khóa theo một commit đã thử), [ffmpeg](https://ffmpeg.org/) và [uv](https://github.com/astral-sh/uv). Claude dùng theo [điều khoản của Anthropic](https://www.anthropic.com/legal). Model chỉ cho phi thương mại như OmniVoice (CC-BY-NC) bị chặn trong app.

## Dùng có trách nhiệm

- **Sự đồng ý:** chỉ dùng mặt và giọng của chính bạn, do bạn tạo ra, hoặc đã được cho phép bằng văn bản. Thêm giọng mẫu bắt buộc ghi căn cứ đồng ý, và giọng lấy từ preset thiết kế của app khác bị chặn.
- **Gắn nhãn:** bật nhãn "nội dung do AI tạo" của nền tảng khi đăng. Bước Render sẽ nhắc bạn.
- **Trung thực:** không nói những điều sản phẩm không làm được, và không giới thiệu nhân vật AI như một khách hàng thật.
- Bạn chịu trách nhiệm về những gì mình làm và đăng bằng UGC Studio.

## Xử lý sự cố

<details>
<summary><b>Windows SmartScreen chặn file exe</b></summary>

Bản dựng chưa được ký số. Bấm **More info → Run anyway**. Muốn chắc thì so file với mã `.sha256` trong bản phát hành trước.
</details>

<details>
<summary><b>Đang cài thì dừng giữa chừng (tắt app, mất Wi-Fi)</b></summary>

Mở lại app. App tự quay về màn cài và tải tiếp từ phần đã tải dở, các dòng đã xong không tải lại. Dòng bị lỗi có nút **Thử lại**.
</details>

<details>
<summary><b>ComfyUI của tôi bị báo "quá cũ" hoặc "thiếu node"</b></summary>

App không bao giờ sửa bản ComfyUI không do nó cài. Bạn tự cập nhật (màn cài có hướng dẫn), hoặc chọn **Cài bản riêng cho app**.
</details>

<details>
<summary><b>Render báo thiếu model khi dùng ComfyUI của tôi</b></summary>

ComfyUI chỉ thấy thư mục model có khai trong `extra_model_paths.yaml`. Vào **Kiểm tra máy → Cài đặt lần đầu**, tích ô đồng ý ở bước 2, app sẽ thêm mục `ugc_studio:` (có sao lưu `.bak`).
</details>

<details>
<summary><b>Báo "không thấy Claude"</b></summary>

Chạy `claude auth login` trong terminal, hoặc chuyển sang API key ở **Cài đặt → Claude**.
</details>

<details>
<summary><b>Video đã xong nhưng không phát được trong app</b></summary>

WebView2 chặn phát video `file://` trên máy. Dùng nút **Mở bằng trình phát** hoặc **Mở thư mục** ở bước Render.
</details>

Log nằm ở `logs\app.log` và `logs\install-*.log` trong `%LOCALAPPDATA%\UGCStudio` (hoặc trong thư mục repo khi chạy từ mã nguồn). Log của từng lần render là `run.log` trong thư mục video đó.

## Phát triển

<details>
<summary><b>Chạy từ mã nguồn</b></summary>

Cần Windows và Python 3.11.

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -r requirements.txt
.venv/Scripts/python.exe -m ugc_studio.app
```

Đóng gói exe một file:

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1   # → dist\UGC Studio.exe
```

Push một tag `v*` sẽ chạy `.github/workflows/release.yml`: build exe, kiểm giới hạn dung lượng, rồi đính kèm exe và mã SHA-256 vào bản phát hành trên GitHub.
</details>

```text
ugc_studio/   Lõi Python: api.py (cầu nối UI), jobs, render, setup_detect/setup_runner, policy, voices, models
ui/           Giao diện JS thuần: index.html, router.js, screens/, lib/
pipeline/     Script render chạy trong venv riêng (workflow ComfyUI, giọng, ráp video)
packaging/    Spec PyInstaller và script build
```

Dữ liệu của bạn nằm ngoài code, trong thư mục dữ liệu bạn chọn: `products/<mã>/`, `videos/<mã>/`, `chars/<mã>/`. Mỗi lần ghi đè đều để lại một bản `.bak` cạnh file cũ.

| Lớp | Công nghệ |
|---|---|
| Vỏ desktop | pywebview (WebView2), PyInstaller một file |
| Giao diện | Module JavaScript thuần, theme CSS sáng và tối |
| Lõi | Python 3.11, ưu tiên thư viện chuẩn |
| Viết kịch bản | Claude Code CLI hoặc Anthropic API |
| Ảnh và video | ComfyUI, Qwen-Image-Edit, Wan 2.1, InfiniteTalk |
| Giọng | VoxCPM2, faster-whisper |
| Ráp video | ffmpeg |
| Trình cài | uv, requirements khóa phiên bản, chỉ tải từ host trong danh sách cho phép |

## Lượt sao

Nếu UGC Studio giúp bạn đỡ một buổi quay, hãy cho repo một ⭐ để người khác dễ tìm thấy.

[![Biểu đồ lượt sao](https://api.star-history.com/svg?repos=tuanntq99/ugc-studio&type=Date)](https://star-history.com/#tuanntq99/ugc-studio&Date)

## Giấy phép

Mã nguồn UGC Studio phát hành theo [giấy phép MIT](LICENSE). Model và công cụ bên thứ ba giữ giấy phép riêng của chúng (xem [Model và giấy phép](#model-và-giấy-phép)).
