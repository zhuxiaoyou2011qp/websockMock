param(
    [string]$PythonExe = "python",
    [switch]$SkipDev
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Venv = Join-Path $Root ".venv"
$VenvPython = Join-Path $Venv "Scripts\python.exe"

Write-Host "[0/4] checking Python: $PythonExe"
try {
    & $PythonExe -c "import sys; assert sys.version_info >= (3, 10), sys.version"
} catch {
    throw "Python 不可用或版本过低（需要 3.10+）。请用 -PythonExe 指定 python.exe，例如：scripts\bootstrap.ps1 -PythonExe 'C:\Python312\python.exe'"
}

# pip 临时目录/缓存放到工作区，避免 C 盘空间不足和沙箱对系统 TEMP 的限制
$PipTmp = Join-Path $Root ".pip-tmp"
New-Item -ItemType Directory -Force -Path $PipTmp | Out-Null
$env:TEMP = $PipTmp
$env:TMP = $PipTmp
$env:PIP_CONFIG_FILE = Join-Path $Root "pip.ini"
$env:PIP_CACHE_DIR = Join-Path $PipTmp "pip-cache"

if (-not (Test-Path $VenvPython)) {
    Write-Host "[1/4] creating venv at $Venv using $PythonExe"
    & $PythonExe -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "venv creation failed" }
}

Write-Host "[2/4] upgrading pip (douban mirror)"
& $VenvPython -m pip install --upgrade pip --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }

Write-Host "[3/4] installing runtime requirements"
& $VenvPython -m pip install -r (Join-Path $Root "requirements.txt") --disable-pip-version-check
if ($LASTEXITCODE -ne 0) { throw "runtime dependency install failed" }

if (-not $SkipDev) {
    Write-Host "[3/4] installing dev requirements"
    & $VenvPython -m pip install -r (Join-Path $Root "dev-requirements.txt") --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { throw "dev dependency install failed" }
}

Write-Host "[4/4] verifying imports"
& $VenvPython -c "import PySide6; print('PySide6', PySide6.__version__)"
if ($LASTEXITCODE -ne 0) { throw "PySide6 import failed" }
& $VenvPython -c "from PySide6.QtWebSockets import QWebSocket, QWebSocketServer; print('QtWebSockets ok')"
if ($LASTEXITCODE -ne 0) {
    Write-Host "QtWebSockets missing in PySide6-Essentials; installing full PySide6"
    & $VenvPython -m pip install "PySide6==6.8.3" --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { throw "full PySide6 install failed" }
    & $VenvPython -c "from PySide6.QtWebSockets import QWebSocket, QWebSocketServer; print('QtWebSockets ok')"
    if ($LASTEXITCODE -ne 0) { throw "QtWebSockets still missing" }
}

Write-Host "bootstrap done: $VenvPython"
