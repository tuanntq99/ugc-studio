"""Điểm vào của UGC Studio.exe (PyInstaller cần script, không chạy được `-m ugc_studio.app`)."""
from ugc_studio.app import main

if __name__ == "__main__":
    main()
