"""Dựng track tiếng kiểu clip điện thoại: lặng đầu + câu + lặng đuôi, trộn tiếng phòng, EQ mic, nén, loudnorm.

  python build_track.py --voice cont_s2.wav --roomtone ref/veo_roomtone.wav --lead 1.4 --total 10 --out track.wav
"""
import argparse
import subprocess


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--voice", required=True)
    ap.add_argument("--roomtone", required=True, help="vài giây tiếng phòng không có lời (~-47 dB)")
    ap.add_argument("--lead", type=float, default=1.4, help="giây lặng trước khi nói (Veo: 1,4)")
    ap.add_argument("--total", type=float, default=10.0, help="tổng độ dài (phần còn lại là lặng đuôi)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    ms = int(a.lead * 1000)
    fc = (f"[0:a]aresample=48000,highpass=f=110,lowpass=f=11000,"
          f"acompressor=threshold=-20dB:ratio=3:attack=5:release=80,adelay={ms}|{ms},apad=whole_dur={a.total}[v];"
          f"[1:a]aresample=48000,atrim=0:{a.total}[r];"
          f"[v][r]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-16:TP=-1.5:LRA=7")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", a.voice, "-stream_loop", "-1", "-i", a.roomtone,
                    "-filter_complex", fc, "-ac", "1", "-ar", "48000", "-t", str(a.total), a.out], check=True)
    print(f"-> {a.out}")


if __name__ == "__main__":
    main()
