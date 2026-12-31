# Build Orphans66 as a single-file portable Windows exe in release\Orphans66.exe.
# Requires PyInstaller in the build Python:  python -m pip install --user pyinstaller
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = 'C:\Users\Clementine\AppData\Local\Programs\Python\Python314\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    $python = (Get-Command python -ErrorAction Stop).Source
}

& $python -B -m PyInstaller --version *> $null
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller is not installed for $python. Run: $python -m pip install --user pyinstaller"
}

$icon = Join-Path $root 'assets\orphans66.ico'
$logo = Join-Path $root 'assets\logo-56.png'
$empty = Join-Path $root 'assets\empty.png'
$arrowUp = Join-Path $root 'assets\arrow-up.png'
$arrowDown = Join-Path $root 'assets\arrow-down.png'
$releaseDir = Join-Path $root 'release'
$workDir = Join-Path $root 'build\pyinstaller'
$specDir = Join-Path $root 'build'
New-Item -ItemType Directory -Force -Path $releaseDir, $workDir, $specDir | Out-Null

& $python -B -m PyInstaller --noconfirm --clean --onefile --windowed --name Orphans66 `
    --icon $icon `
    --add-data "$logo;assets" `
    --add-data "$empty;assets" `
    --add-data "$icon;assets" `
    --add-data "$arrowUp;assets" `
    --add-data "$arrowDown;assets" `
    --distpath $releaseDir `
    --workpath $workDir `
    --specpath $specDir `
    (Join-Path $root 'Orphans66.pyw')
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed with exit code $LASTEXITCODE"
}

$exe = Join-Path $releaseDir 'Orphans66.exe'
$item = Get-Item -LiteralPath $exe
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $exe).Hash
"Built $($item.FullName)"
"Size: $($item.Length) bytes"
"SHA-256: $hash"
