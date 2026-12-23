[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$SourceRoot,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{40}$')][string]$ExpectedSourceCommit,
    [Parameter(Mandatory)][string]$PackPython,
    [Parameter(Mandatory)][string]$UpdaterPublicKeyFile,
    [Parameter(Mandatory)][string]$SevenZip,
    [string]$ToolchainBin = 'C:\msys64\mingw64\bin',
    [ValidateRange(1,16)][int]$CargoJobs = 2,
    [switch]$VerifyOnly
)
# This is a new stable pre-signing entrypoint, not promotion of a local-only
# candidate. It never reads a signing secret, signs, writes latest.json or
# publishes. A later, independently authorized operation may sign the exact
# verified SHA-256 bytes and verify installation/upgrade before publication.
$ErrorActionPreference = 'Stop'
$SourceRoot = (Resolve-Path -LiteralPath $SourceRoot).Path
$PackPython = (Resolve-Path -LiteralPath $PackPython).Path
$UpdaterPublicKeyFile = (Resolve-Path -LiteralPath $UpdaterPublicKeyFile).Path
$SevenZip = (Resolve-Path -LiteralPath $SevenZip).Path
if ((Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path -ne $SourceRoot) {
    throw 'Execute this script from the exact locked source checkout.'
}
foreach ($name in @('TAURI_SIGNING_PRIVATE_KEY', 'TAURI_SIGNING_PRIVATE_KEY_PATH', 'TAURI_SIGNING_PRIVATE_KEY_PASSWORD')) {
    if (Test-Path -LiteralPath "Env:$name") {
        throw 'Run this pre-signing build in a clean shell without signing-secret environment variables.'
    }
}
if ((Test-Path -LiteralPath (Join-Path $SourceRoot '.pla-r5-build-workspace.json')) -or
    (Test-Path -LiteralPath (Join-Path $SourceRoot 'DO_NOT_PUBLISH.txt'))) {
    throw 'Local-only workspaces are never eligible for stable pre-signing.'
}
$prep = Join-Path $SourceRoot '.desktop-build\desktop-stable-preparation'
$snapshot = Join-Path $prep 'source-snapshot.json'
$resources = Join-Path $prep 'resource-evidence.json'
$report = Join-Path $prep 'packaged-mcp-report.json'
$manifestPath = Join-Path $prep 'preparation-manifest.json'
$manifest = Get-Content -LiteralPath $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
function Hash-Lower([string]$path) {
    (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}
if ($manifest.source_commit -ne $ExpectedSourceCommit -or
    $manifest.preparation_complete -ne $true -or $manifest.publishable -ne $false -or
    $manifest.signing_authorized -ne $false -or
    $manifest.source_snapshot_sha256 -ne (Hash-Lower $snapshot) -or
    $manifest.resource_evidence_sha256 -ne (Hash-Lower $resources) -or
    $manifest.packaged_mcp_report_sha256 -ne (Hash-Lower $report)) {
    throw 'Fresh preparation manifest does not bind the locked source and acceptance evidence.'
}
$verifier = Join-Path $PSScriptRoot 'verify_desktop_stable_candidate.py'
$common = @('--root', $SourceRoot, '--source-snapshot', $snapshot,
            '--resource-evidence', $resources, '--report', $report,
            '--public-key', $UpdaterPublicKeyFile)
& $PackPython -B $verifier prebuild @common
if ($LASTEXITCODE -ne 0) { throw 'Stable pre-signing verification failed; no Tauri build started.' }
if ($VerifyOnly) { Write-Output 'Stable prebuild evidence verified; not publishable.'; return }
$target = Join-Path $prep 'cargo-target-stable'
$presign = Join-Path $prep 'presign-do-not-publish'
if ((Test-Path -LiteralPath $target) -or (Test-Path -LiteralPath $presign)) {
    throw 'Stable build or output already exists. Retain it for investigation; do not overwrite or replay.'
}
if (-not (Test-Path -LiteralPath (Join-Path $ToolchainBin 'windres.exe') -PathType Leaf)) {
    throw 'Explicit Windows GNU toolchain not available.'
}
if (-not (Test-Path -LiteralPath (Join-Path $prep 'cargo-home') -PathType Container)) {
    throw 'Fresh preparation must include the reviewed locked Cargo cache.'
}
New-Item -ItemType Directory -Path $presign | Out-Null
[IO.File]::WriteAllText((Join-Path $presign 'PENDING_SIGNING_AND_ACCEPTANCE.txt'),
    "DO NOT UPLOAD. Stable 2.0.0 pre-signing candidate only. No release authorization." + [Environment]::NewLine)
$overlay = Get-Content -LiteralPath (Join-Path $SourceRoot 'desktop\src-tauri\tauri.updater.conf.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$pubkey = [IO.File]::ReadAllText($UpdaterPublicKeyFile,[Text.Encoding]::UTF8).Trim()
$overlay.plugins.updater.pubkey = $pubkey
$overlayPath = Join-Path $presign 'tauri.updater.generated.conf.json'
[IO.File]::WriteAllText($overlayPath, ($overlay | ConvertTo-Json -Depth 20))
$log = Join-Path $presign 'tauri-build.log'
$old = @{}
foreach ($name in @('PATH','CARGO_HOME','CARGO_TARGET_DIR','CARGO_BUILD_JOBS','CARGO_NET_OFFLINE',
                    'PLA_UPDATER_PUBLIC_KEY','npm_config_cache','npm_config_offline')) {
    $old[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
$oldLocation = Get-Location
try {
    $env:PATH = "$ToolchainBin;$($old.PATH)"
    $env:CARGO_HOME = Join-Path $prep 'cargo-home'
    $env:CARGO_TARGET_DIR = $target
    $env:CARGO_BUILD_JOBS = [string]$CargoJobs
    $env:CARGO_NET_OFFLINE = 'true'
    $env:npm_config_cache = Join-Path $prep 'npm-cache'
    $env:npm_config_offline = 'true'
    $env:PLA_UPDATER_PUBLIC_KEY = $pubkey
    Set-Location -LiteralPath (Join-Path $SourceRoot 'desktop')
    # Tauri CLI 2.12.2 --no-sign leaves the updater bundle marker patch
    # enabled. Do NOT use --no-binary-patching. The exact NSIS executable
    # can be signed later without exposing secrets to this long build.
    $ErrorActionPreference = 'Continue'
    & npm.cmd run build -- --bundles nsis --no-sign --config $overlayPath -- --locked 2>&1 |
        Out-File -FilePath $log -Encoding utf8
    $exitCode = $LASTEXITCODE
    $ErrorActionPreference = 'Stop'
    if ($exitCode -ne 0) { throw "Stable Tauri pre-signing build failed: $exitCode" }
} finally {
    Set-Location -LiteralPath $oldLocation
    foreach ($name in $old.Keys) {
        [Environment]::SetEnvironmentVariable($name, $old[$name], 'Process')
    }
}
$bundle = Join-Path $target 'release\bundle\nsis'
$built = @(Get-ChildItem -LiteralPath $bundle -Filter 'PLA Desktop_2.0.0_x64-setup.exe' -File)
if ($built.Count -ne 1) { throw 'Expected exactly one newly built versioned NSIS installer.' }
if (Test-Path -LiteralPath "$($built[0].FullName).sig") {
    throw 'Unexpected signature from pre-signing build.'
}
$installer = Join-Path $presign 'PLA.Desktop_2.0.0_x64-setup.exe'
Copy-Item -LiteralPath $built[0].FullName -Destination $installer
$nsi = Join-Path $target 'release\nsis\x64\installer.nsi'
$evidence = Join-Path $presign 'pre-signing-candidate.json'
& $PackPython -B $verifier installer @common --installer $installer --nsi $nsi --seven-zip $SevenZip --build-log $log --evidence $evidence
if ($LASTEXITCODE -ne 0) {
    throw 'Actual NSIS or postbuild resource/source verification failed; artifact remains unpublishable.'
}
Write-Output 'Stable pre-signing artifact and material verification complete. No signature/public release/installer acceptance implied.'
