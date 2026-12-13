# Build UGC Studio.exe (một file, kèm pipeline/) rồi tạo lối tắt Desktop + Start Menu.
# Chạy từ thư mục ugc-studio:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$py = Join-Path $root '.venv\Scripts\python.exe'
& $py -m pip install -q pyinstaller
& $py packaging\make_icon.py
& $py -m PyInstaller --noconfirm --clean --distpath dist --workpath build packaging\ugc-studio.spec
$exe = Join-Path $root 'dist\UGC Studio.exe'
if (-not (Test-Path $exe)) { throw "Không thấy $exe" }
$sh = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    $lnk = $sh.CreateShortcut((Join-Path $dir 'UGC Studio.lnk'))
    $lnk.TargetPath = $exe
    $lnk.WorkingDirectory = Split-Path $exe
    $lnk.IconLocation = "$exe,0"
    $lnk.Save()
}
Write-Output "Xong: $exe (+ lối tắt Desktop, Start Menu)"
