$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$pyinstaller = Join-Path $root ".venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $pyinstaller)) {
    $pyinstaller = "pyinstaller"
}

# 用 Start-Process 隔离 PyInstaller 的 stderr，避免 PowerShell 把 warning 当异常
$out = Join-Path $root "build\build.log"
$err = Join-Path $root "build\build.err"
$proc = Start-Process -FilePath $pyinstaller `
    -ArgumentList "build\app.spec", "--noconfirm", "--clean" `
    -WorkingDirectory $root -NoNewWindow -Wait -PassThru `
    -RedirectStandardOutput $out -RedirectStandardError $err

if ($proc.ExitCode -ne 0) {
    Get-Content $err -Tail 30
    throw "PyInstaller 失败，退出码 $($proc.ExitCode)"
}

if (Test-Path "docs\使用说明.txt") {
    Copy-Item "docs\使用说明.txt" "dist\使用说明.txt" -Force
}

$exe = Get-Item "dist\VentMonitor.exe"
"dist\VentMonitor.exe  {0:N1} MB" -f ($exe.Length / 1MB)
