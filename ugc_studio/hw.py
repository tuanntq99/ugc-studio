"""Đọc thông số máy cho màn Kiểm máy: GPU (nvidia-smi), RAM/CPU/ổ đĩa (một lệnh PowerShell).
Lỗi ở đâu thì mục đó là None/[]; không bao giờ raise. Không gửi kết quả này cho Claude."""
import base64
import copy
import json
import subprocess
import time
from pathlib import Path

TIMEOUT = 10
CACHE_S = 60
SLACK = 0.95   # máy báo RAM/VRAM thiếu chút so với số ghi trên hộp (32 GB → 31,7 GiB; 16 GB → 15,99 GiB)
STANDARD = {
    "min": {"vram_gb": 8, "ram_gb": 32, "nvme_free_gb": 100},
    "rec": {"vram_gb": 16, "ram_gb": 64, "nvme_total_gb": 900, "nvme_free_gb": 100},
}
NVSMI = ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"]
PS_SCRIPT = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$cs=Get-CimInstance Win32_ComputerSystem
$cpu=(Get-CimInstance Win32_Processor | Select-Object -First 1).Name
$pd=@(Get-PhysicalDisk)
$disks=@(foreach($p in Get-Partition){
  $l=[string]$p.DriveLetter
  if($l -notmatch '^[A-Za-z]$'){continue}
  $d=$pd | Where-Object {[string]$_.DeviceId -eq [string]$p.DiskNumber} | Select-Object -First 1
  $v=Get-Volume -DriveLetter $l
  [pscustomobject]@{letter=$l;bus=[string]$d.BusType;media=[string]$d.MediaType;size=$v.Size;free=$v.SizeRemaining}
})
[pscustomobject]@{ram=$cs.TotalPhysicalMemory;cpu=$cpu;disks=$disks} | ConvertTo-Json -Compress -Depth 4
"""
# -EncodedCommand (UTF-16LE base64) để khỏi lo dấu nháy khi truyền qua dòng lệnh Windows
PS = ["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand",
      base64.b64encode(PS_SCRIPT.encode("utf-16-le")).decode("ascii")]

_cache: tuple[float, dict] | None = None


def _run(runner, cmd):
    return runner(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                  timeout=TIMEOUT, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _gb(n) -> float | None:
    try:
        v = float(n)
    except (TypeError, ValueError):
        return None
    return round(v / 2**30, 1) if v >= 0 else None


def _gpu(runner) -> dict | None:
    """Card có VRAM lớn nhất; thiếu nvidia-smi, treo, lỗi gì cũng trả None."""
    try:
        p = _run(runner, NVSMI)
        if p.returncode != 0:
            return None
        best = None
        for line in (p.stdout or "").splitlines():
            parts = [s.strip() for s in line.rsplit(",", 2)]
            if len(parts) != 3 or not parts[0]:
                continue
            try:
                vram = round(float(parts[1]) / 1024, 1)
            except ValueError:
                continue
            if best is None or vram > best["vram_gb"]:
                best = {"name": parts[0], "vram_gb": vram, "driver": parts[2]}
        return best
    except Exception:
        return None


def _kind(bus: str, media: str) -> str:
    if bus.strip().lower() == "nvme":
        return "NVMe"
    m = media.strip().upper()
    return m if m in ("SSD", "HDD") else "?"


def _system(runner) -> dict:
    """RAM, CPU, ổ đĩa từ một lệnh PowerShell. Lỗi → None/[] cho từng mục."""
    try:
        p = _run(runner, PS)
        data = json.loads(p.stdout or "") if p.returncode == 0 else {}
    except Exception:
        data = {}
    if not isinstance(data, dict):
        data = {}
    cpu = data.get("cpu")
    cpu = cpu.strip() if isinstance(cpu, str) and cpu.strip() else None
    raw = data.get("disks") or []
    if isinstance(raw, dict):   # PowerShell có lúc bỏ mảng khi chỉ có một ổ
        raw = [raw]
    disks = []
    for d in raw if isinstance(raw, list) else []:
        if not isinstance(d, dict):
            continue
        letter = str(d.get("letter") or "").strip().upper()
        total, free = _gb(d.get("size")), _gb(d.get("free"))
        if len(letter) != 1 or not letter.isalpha() or total is None or free is None:
            continue
        disks.append({"letter": letter, "kind": _kind(str(d.get("bus") or ""), str(d.get("media") or "")),
                      "total_gb": total, "free_gb": free})
    return {"ram_gb": _gb(data.get("ram")), "cpu": cpu, "disks": disks}


def probe(*, runner=None, fresh: bool = False) -> dict:
    """Thông số máy. Cache 60 s chỉ áp cho runner mặc định (test tiêm runner luôn đọc mới)."""
    global _cache
    use_cache = runner is None
    if use_cache and not fresh and _cache and time.monotonic() - _cache[0] < CACHE_S:
        return copy.deepcopy(_cache[1])
    r = runner or subprocess.run
    info = {"gpu": _gpu(r), **_system(r)}
    if use_cache:
        _cache = (time.monotonic(), info)
    return copy.deepcopy(info)


def _level(v, rec, mn) -> str:
    if v is None:
        return "low"
    if v >= SLACK * rec:
        return "ok"
    return "min" if v >= SLACK * mn else "low"


def nvme_space(info) -> tuple[list, float, float]:
    nv = [d for d in (info or {}).get("disks") or [] if d.get("kind") == "NVMe"]
    return nv, sum(d.get("free_gb") or 0 for d in nv), sum(d.get("total_gb") or 0 for d in nv)


def grade(info) -> dict:
    """Mỗi mục "ok" (khuyến nghị) | "min" (tối thiểu) | "low" (dưới tối thiểu hoặc không đọc được)."""
    info = info or {}
    rec, mn = STANDARD["rec"], STANDARD["min"]
    nv, free, total = nvme_space(info)
    if not nv or free < mn["nvme_free_gb"]:
        nvme = "low"
    elif total >= rec["nvme_total_gb"] and free >= rec["nvme_free_gb"]:
        nvme = "ok"
    else:
        nvme = "min"
    return {"gpu": _level((info.get("gpu") or {}).get("vram_gb"), rec["vram_gb"], mn["vram_gb"]),
            "ram": _level(info.get("ram_gb"), rec["ram_gb"], mn["ram_gb"]),
            "nvme": nvme}


def suggest_dirs(info, default_model_dir: Path) -> dict:
    """model_dir: ổ NVMe trống nhất (giữ mặc định nếu đã nằm trên ổ đó); export_dir: ổ trống nhất."""
    disks = (info or {}).get("disks") or []
    default = str(default_model_dir)
    if not disks:
        return {"model_dir": default, "export_dir": str(Path.home() / "Videos" / "UGC Studio")}
    nv = [d for d in disks if d.get("kind") == "NVMe"] or disks
    best = max(nv, key=lambda d: d.get("free_gb") or 0)["letter"]
    same = len(default) > 1 and default[1] == ":" and default[0].upper() == best
    exp = max(disks, key=lambda d: d.get("free_gb") or 0)["letter"]
    return {"model_dir": default if same else rf"{best}:\AI\models",
            "export_dir": rf"{exp}:\UGC Studio\Video"}
