"""Đo chỉ số hình: rung máy (dịch chuyển toàn khung), chuyển động đầu, độ nét, hạt nhiễu, màu."""
import sys
import cv2
import numpy as np

casc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")


def metrics(path):
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS)
    prev = None
    shifts, faces, sharp, noise, sat, bright = [], [], [], [], [], []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        f = cv2.resize(f, (360, 640))
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY).astype(np.float32)
        # nền phía trên (rèm, tường) để đo rung máy, tránh người
        bg = g[0:200, :]
        if prev is not None:
            (dx, dy), _ = cv2.phaseCorrelate(prev, bg)
            shifts.append((dx, dy))
        prev = bg
        fs = casc.detectMultiScale(g.astype(np.uint8), 1.1, 5, minSize=(60, 60))
        if len(fs):
            x, y, w, h = max(fs, key=lambda r: r[2] * r[3])
            faces.append((x + w / 2, y + h / 2, w))
            roi = g[y:y + h, x:x + w]
            sharp.append(cv2.Laplacian(roi, cv2.CV_32F).var())
        flat = g[20:120, 150:300]  # mảng tường phẳng
        noise.append(np.std(flat - cv2.GaussianBlur(flat, (5, 5), 0)))
        hsv = cv2.cvtColor(f, cv2.COLOR_BGR2HSV)
        sat.append(hsv[..., 1].mean())
        bright.append(hsv[..., 2].mean())
    s = np.array(shifts)
    fc = np.array(faces)
    cam_path = np.cumsum(s, axis=0) if len(s) else np.zeros((1, 2))
    out = {
        "fps": round(fps, 2),
        "frames": len(bright),
        "camera_jitter_px_per_frame": round(float(np.mean(np.linalg.norm(s, axis=1))), 3) if len(s) else 0,
        "camera_drift_range_px": [round(float(np.ptp(cam_path[:, 0])), 1), round(float(np.ptp(cam_path[:, 1])), 1)],
        "face_found_ratio": round(len(fc) / max(1, len(bright)), 2),
        "head_move_std_px": [round(float(np.std(fc[:, 0])), 1), round(float(np.std(fc[:, 1])), 1)] if len(fc) else None,
        "head_speed_px_per_frame": round(float(np.mean(np.linalg.norm(np.diff(fc[:, :2], axis=0), axis=1))), 2) if len(fc) > 2 else None,
        "face_size_std_px(zoom/lean)": round(float(np.std(fc[:, 2])), 1) if len(fc) else None,
        "face_sharpness_laplacian": round(float(np.median(sharp)), 1) if sharp else None,
        "grain_on_wall": round(float(np.mean(noise)), 3),
        "saturation": round(float(np.mean(sat)), 1),
        "brightness": round(float(np.mean(bright)), 1),
    }
    return out


for p in sys.argv[1:]:
    print(p.split("/")[-1], metrics(p))
