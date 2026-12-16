param([string]$Python = "", [switch]$ExtensionOnly)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
if (-not $Python) {
    $candidate = Join-Path $root ".desktop-build\venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $candidate) { $Python = $candidate }
    else { $Python = "python" }
}
$dist = Join-Path $PSScriptRoot "dist"
$extension = Join-Path $dist "extension"
New-Item -ItemType Directory -Force -Path $extension | Out-Null
Copy-Item -Path (Join-Path $PSScriptRoot "extension\*") -Destination $extension -Force
Get-ChildItem $extension -Filter "*.js" | ForEach-Object {
    & node --check $_.FullName
    if ($LASTEXITCODE -ne 0) { throw "Invalid JavaScript: $($_.Name)" }
}
if ($ExtensionOnly) {
    Write-Host "Load unpacked: $extension"
    return
}
# Conda-backed venvs resolve SQLite, ctypes and crypto DLLs from Library/bin.
$basePrefix = (& $Python -c "import sys; print(sys.base_prefix)").Trim()
if ($LASTEXITCODE -ne 0) { throw "Unable to resolve build Python" }
$condaDlls = Join-Path $basePrefix "Library\bin"
if (Test-Path -LiteralPath $condaDlls) {
    $env:PATH = "$condaDlls;$env:PATH"
}
& $Python -m PyInstaller --noconfirm --onedir --console --name pla-browser-host --paths (Join-Path $root "src") --exclude-module tooling --exclude-module execution --distpath (Join-Path $dist "native") --workpath (Join-Path $PSScriptRoot "build") --specpath (Join-Path $PSScriptRoot "build") (Join-Path $PSScriptRoot "native\host.py")
if ($LASTEXITCODE -ne 0) { throw "Native host build failed" }
Write-Host "Load unpacked: $extension"
Write-Host "Native host: $(Join-Path $dist 'native\pla-browser-host\pla-browser-host.exe')"
