[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Workspace,
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][string]$ModeSource,
    [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ExpectedModeManifestSha256,
    [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$ExpectedRuntimePythonDllSha256,
    [string]$ToolchainBin = 'C:\msys64\mingw64\bin',
    [switch]$VerifyOnly
)
$ErrorActionPreference = 'Stop'
$project = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$owned = [IO.Path]::GetFullPath((Join-Path $project '.desktop-build\r5-ws')) + [IO.Path]::DirectorySeparatorChar
$Workspace = (Resolve-Path -LiteralPath $Workspace).Path
if (-not $Workspace.StartsWith($owned, [StringComparison]::OrdinalIgnoreCase) -or
    -not (Test-Path -LiteralPath (Join-Path $Workspace '.pla-r5-build-workspace.json') -PathType Leaf)) {
    throw 'Desktop-only bundle requires a private, recorded build snapshot. Shared and production trees are not eligible.'
}
$marker = Get-Content -LiteralPath (Join-Path $Workspace '.pla-r5-build-workspace.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($marker.publishable -ne $false) { throw 'This entrypoint only creates unsigned local-test candidates.' }
$Python = (Resolve-Path -LiteralPath $Python).Path
$ModeSource = (Resolve-Path -LiteralPath $ModeSource).Path
$res = Join-Path $Workspace 'desktop\src-tauri\resources'
$runtime = Join-Path $res 'runtime'
$build = Join-Path $Workspace '.desktop-build'
$mode = Join-Path $res 'mode-engine'
if (-not (Test-Path -LiteralPath $runtime -PathType Container)) { throw 'Stage the freshly frozen Runtime first.' }
$dll = Join-Path $runtime '_internal\python313.dll'
if ((Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash -ne $ExpectedRuntimePythonDllSha256) {
    throw 'Runtime Python DLL does not match the explicit baseline.'
}
if (@(Get-ChildItem -LiteralPath $runtime -Recurse -Force -File | Where-Object { $_.Name -in @('python311.dll','python314.dll') }).Count) {
    throw 'Obsolete Python DLL in the frozen Runtime.'
}
$gate = Join-Path $PSScriptRoot 'stage_desktop_only_mode_engine.py'
$action = if (Test-Path -LiteralPath $mode) { 'verify' } else { 'stage' }
if ($VerifyOnly -and $action -ne 'verify') { throw 'Backend-only resource is missing; verify will not stage files.' }
& $Python $gate $action --source $ModeSource --expected-manifest-sha256 $ExpectedModeManifestSha256 --destination $mode
if ($LASTEXITCODE -ne 0) { throw 'Backend-only stage verification failed.' }
foreach ($item in Get-ChildItem -LiteralPath $res -Recurse -Force) {
    $relative = $item.FullName.Substring($res.Length).TrimStart('\').Replace('\','/')
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 -or
        $relative -match '^(browser_extension|mode-engine/extension)(/|$)' -or
        $item.Name -in @('pla-browser-host.exe','native-host.json','host-config.json')) {
        throw "Forbidden or linked Desktop payload: $relative"
    }
}
$cfg = Get-Content -LiteralPath (Join-Path $Workspace 'desktop\src-tauri\tauri.conf.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$map = $cfg.bundle.resources
if (@($map.PSObject.Properties).Count -ne 3 -or $map.'resources/' -ne 'resources/' -or
    $map.'native/WebView2Loader.dll' -ne 'WebView2Loader.dll' -or $map.'icons/icon.ico' -ne 'pla-desktop.ico') {
    throw 'Unexpected Tauri resource mappings; inspect before bundling.'
}
Write-Output 'Desktop-only resource gate passed (no extension or Native Host).'
if($VerifyOnly) { return }
if (-not (Test-Path -LiteralPath (Join-Path $ToolchainBin 'windres.exe') -PathType Leaf)) {
    throw 'Explicit GNU toolchain directory missing windres.exe.'
}
$oldPath = $env:PATH
$oldTarget = $env:CARGO_TARGET_DIR
$oldJobs = $env:CARGO_BUILD_JOBS
$oldKey = $env:PLA_UPDATER_PUBLIC_KEY
$oldOffline = $env:CARGO_NET_OFFLINE
$oldLocation = Get-Location
try {
    $env:PATH = "$ToolchainBin;$oldPath"
    $env:CARGO_TARGET_DIR = Join-Path $build 'cargo-target'
    $env:CARGO_BUILD_JOBS = '2'
    $env:CARGO_NET_OFFLINE = 'true'
    Remove-Item Env:PLA_UPDATER_PUBLIC_KEY -ErrorAction SilentlyContinue
    Set-Location -LiteralPath (Join-Path $Workspace 'desktop')
    $ErrorActionPreference = 'Continue'
    & npm.cmd run build -- --bundles nsis --no-sign 2>&1 |
        Tee-Object -FilePath (Join-Path $build 'desktop-only-tauri-build.log')
    $rc = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($rc -ne 0) { throw "Desktop-only Tauri build failed: $rc" }
    $nsi = Join-Path $env:CARGO_TARGET_DIR 'release\nsis\x64\installer.nsi'
    & $Python (Join-Path $PSScriptRoot 'verify_desktop_only_nsis.py') $nsi
    if ($LASTEXITCODE -ne 0) { throw 'Generated NSIS failed Desktop-only payload and legacy-cleanup verification.' }
    Write-Output 'Desktop-only NSIS build complete; local acceptance and production handoff remain separate.'
} finally {
    Set-Location -LiteralPath $oldLocation
    $env:PATH = $oldPath
    $env:CARGO_TARGET_DIR = $oldTarget
    $env:CARGO_BUILD_JOBS = $oldJobs
    $env:CARGO_NET_OFFLINE = $oldOffline
    $env:PLA_UPDATER_PUBLIC_KEY = $oldKey
}
