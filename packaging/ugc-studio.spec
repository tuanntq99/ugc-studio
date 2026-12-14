# PyInstaller onefile — gói giao diện (pywebview + ui/) và pipeline/ (setup_runner chép ra <runtime>\pipeline). Model, ComfyUI cài riêng.
# Build: packaging\build.ps1  → dist\UGC Studio.exe
from pathlib import Path

ROOT = Path(SPECPATH).parent
# pipeline/ vào gói dạng data (chép ra <runtime>\pipeline khi cài); bỏ __pycache__
PIPELINE_DATAS = [(str(f), "pipeline") for f in sorted((ROOT / "pipeline").iterdir()) if f.is_file()]

a = Analysis(
    [str(ROOT / "packaging" / "launch.py")],
    pathex=[str(ROOT)],
    datas=PIPELINE_DATAS + [(str(ROOT / "ui"), "ui"), (str(ROOT / "ugc_studio" / "prompts"), "ugc_studio/prompts"),
           (str(ROOT / "ugc_studio" / "policies"), "ugc_studio/policies"),
           (str(ROOT / "ugc_studio" / "defaults"), "ugc_studio/defaults"),
           (str(ROOT / "ugc_studio" / "models_catalog.json"), "ugc_studio")],
    hiddenimports=["webview.platforms.winforms", "webview.platforms.edgechromium"],
    excludes=["pytest", "tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, a.binaries, a.datas, [], name="UGC Studio", upx=False,
          console=False, icon=str(ROOT / "packaging" / "ugc-studio.ico"))
