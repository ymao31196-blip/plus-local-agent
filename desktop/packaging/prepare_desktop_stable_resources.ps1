[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$SourceRoot,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{40}$')][string]$ExpectedSourceCommit,
    [Parameter(Mandatory)][string]$CacheRoot,
    [Parameter(Mandatory)][string]$ModeSource,
    [Parameter(Mandatory)][string]$PackPython,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-fA-F]{64}$')][string]$ExpectedRuntimePythonDllSha256,
    [string]$Wheel = '',
    [string]$LicenseCache = '',
    [string]$ToolchainBin = 'C:\msys64\mingw64\bin'
)
# Fresh production preparation only. No Tauri bundling, signing, installing or publishing.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
function Assert-Ordinary([string]$Path, [bool]$Directory) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -ne 0 -or
        $item.PSIsContainer -ne $Directory) { throw "Not an ordinary input: $Path" }
}
function Require-Sha([string]$Path, [string]$Required) {
    Assert-Ordinary $Path $false
    if ((Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash -ne $Required) {
        throw "SHA256 pin mismatch: $Path"
    }
}
function Digest([string]$Path) {
    (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLowerInvariant()
}
function Invoke-Phase([string]$Name, [scriptblock]$Command, [string]$Log) {
    Write-Output "Starting: $Name"
    $previous = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        . $Command
        $rc = $LASTEXITCODE
    } finally { $ErrorActionPreference = $previous }
    if ($null -eq $rc -or $rc -ne 0) { throw "$Name failed (exit=$rc); inspect $Log" }
    Write-Output "Passed: $Name"
}
function Copy-CacheDirectory([string]$From, [string]$To) {
    Assert-Ordinary $From $true
    New-Item -ItemType Directory -Force -Path $To | Out-Null
    & robocopy.exe $From $To /E /R:0 /W:0 /XJ /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Dependency cache copy failed: $From" }
}
function Copy-Pinned([string]$From, [string]$To, [string]$Required) {
    Require-Sha $From $Required
    Copy-Item -LiteralPath $From -Destination $To
    Require-Sha $To $Required
}
$root = (Resolve-Path -LiteralPath $SourceRoot).Path
$scriptRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
Assert-Ordinary $root $true
if ($root -ne $scriptRoot) { throw 'Invoke the preparation script from its own reviewed source worktree.' }
$head = (& git.exe -C $root rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $head -ne $ExpectedSourceCommit) { throw 'Unexpected Git HEAD' }
$gitRoot = (& git.exe -C $root rev-parse --show-toplevel).Trim().Replace('/', '\')
if ($LASTEXITCODE -ne 0 -or $gitRoot -ne $root) { throw 'SourceRoot must be the exact worktree root' }
$status = @(& git.exe -C $root status --porcelain --untracked-files=normal)
if ($LASTEXITCODE -ne 0 -or $status.Count -ne 0) { throw 'Formal preparation requires a clean worktree' }
if (Test-Path -LiteralPath (Join-Path $root '.pla-r5-build-workspace.json')) {
    throw 'Private local-test snapshots are never eligible for formal preparation'
}
if (Test-Path -LiteralPath (Join-Path $root 'DO_NOT_PUBLISH.txt')) { throw 'Local-test source refused' }
$cfg = Get-Content -LiteralPath (Join-Path $root 'desktop\src-tauri\tauri.conf.json') -Raw | ConvertFrom-Json
if ($cfg.version -ne '2.0.0' -or $cfg.identifier -ne 'io.pla.desktop' -or
    $cfg.bundle.windows.nsis.installMode -ne 'currentUser') { throw 'Expected stable Desktop 2.0.0 with unchanged app identity' }
$out = Join-Path $root '.desktop-build\desktop-stable-preparation'
$res = Join-Path $root 'desktop\src-tauri\resources'
$native = Join-Path $root 'desktop\src-tauri\native'
if (Test-Path -LiteralPath (Split-Path -Parent $out)) {
    Assert-Ordinary (Split-Path -Parent $out) $true
}
foreach ($path in @($out, $res, $native, (Join-Path $root 'desktop\node_modules'),
                      (Join-Path $root 'desktop\browser-component\node_modules'))) {
    if (Test-Path -LiteralPath $path) { throw "Fresh worktree required; will not overwrite $path" }
}
$cache = (Resolve-Path -LiteralPath $CacheRoot).Path
$mode = (Resolve-Path -LiteralPath $ModeSource).Path
$python = (Resolve-Path -LiteralPath $PackPython).Path
Assert-Ordinary $cache $true
Assert-Ordinary $mode $true
Assert-Ordinary $python $false
if (-not $Wheel) { $Wheel = Join-Path $root 'desktop\packaging\reviewed\chatgpt_skill_library-0.5.1-py3-none-any.whl' }
$wheelPath = (Resolve-Path -LiteralPath $Wheel).Path
$wheelPin = 'cbaaaeb1cf5146198a386990b7ec895e36abbd92b61a18f2dc0b5649d84333d1'
$modePin = 'be411fe7c9b9b08b0122c2f565efdb726285b7876267baf011beb6bec0c28228'
Require-Sha $wheelPath $wheelPin
Require-Sha (Join-Path $mode 'PLA_COS_BACKEND_STAGE.json') $modePin
$pins = [ordered]@{
    'python-embed.zip' = '009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b'
    'tunnel16.zip' = '02346814ccd0a9a7a4e6d3d494e225c2befb095ede0c46cbe8d71a8d952acfcc'
    'node-22.16.0.zip' = '21c2d9735c80b8f86dab19305aa6a9f6f59bbc808f68de3eef09d5832e3bfbbd'
    'webview2.zip' = '56c9f26bdd07916a2d1949fb58a5c7e434dfa1173577dca879206050c4e718db'
}
foreach ($entry in $pins.GetEnumerator()) { Require-Sha (Join-Path $cache $entry.Key) $entry.Value }
if (-not $LicenseCache) {
    $LicenseCache = Join-Path (Split-Path -Parent $cache) 'desktop\src-tauri\resources\licenses'
}
$licenseRoot = (Resolve-Path -LiteralPath $LicenseCache).Path
$licensePins = [ordered]@{
    'NODE-LICENSE.txt' = '1ae62e2015784ba438db7b04ebd33f3c4ff3efdb824c111c4ececd99945fd52d'
    'UV-MIT-LICENSE.txt' = '860e3d7a86b84e6a7012c7a635fc64df475cebc6cce34dfeb73a5982ec58176c'
    'UV-APACHE-LICENSE.txt' = 'c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4'
    'WEBVIEW2-RUST-MIT-LICENSE.txt' = '0dcf41516e608bbcb6cdc5229feb7b86fe4a643b85e7df251133c93408fdac73'
}
Assert-Ordinary $licenseRoot $true
foreach ($entry in $licensePins.GetEnumerator()) { Require-Sha (Join-Path $licenseRoot $entry.Key) $entry.Value }
$toolchain = (Resolve-Path -LiteralPath $ToolchainBin).Path
foreach ($tool in @('gcc.exe', 'as.exe', 'ld.exe', 'windres.exe')) {
    Assert-Ordinary (Join-Path $toolchain $tool) $false
}
New-Item -ItemType Directory -Path $out -Force | Out-Null
$verifier = Join-Path $root 'desktop\packaging\verify_desktop_stable_candidate.py'
$sourceEvidence = Join-Path $out 'source-snapshot.json'
$resourceEvidence = Join-Path $out 'resource-evidence.json'
$report = Join-Path $out 'packaged-mcp-report.json'
# No source/resource build writes occur until this exact clean source manifest succeeds.
& $python -E -B -s $verifier snapshot --root $root --expected-source-commit $ExpectedSourceCommit --evidence $sourceEvidence
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $sourceEvidence -PathType Leaf)) { throw 'Clean source snapshot failed' }

$oldPath = $env:PATH
$oldLocation = Get-Location
# These variables contain only tooling/configuration paths. Never import/export signing secrets.
$envNames = @('CARGO_HOME','CARGO_NET_OFFLINE','NPM_CONFIG_CACHE','NPM_CONFIG_OFFLINE',
    'NPM_CONFIG_AUDIT','NPM_CONFIG_FUND','NPM_CONFIG_LOGS_MAX','TEMP','TMP',
    'PYTHONDONTWRITEBYTECODE','PYTHONNOUSERSITE')
$oldEnv = @{}
foreach ($n in $envNames) { $oldEnv[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }
try {
    Set-Location -LiteralPath $root
    $env:PATH = "$toolchain;$env:USERPROFILE\.cargo\bin;$oldPath"
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:PYTHONNOUSERSITE = '1'
    New-Item -ItemType Directory -Path (Join-Path $out 'temp-mcp') | Out-Null
    $env:TEMP = Join-Path $out 'temp-mcp'
    $env:TMP = $env:TEMP

    # Verify the existing read-only tool environment against the complete dependency lock.
    $probe = Join-Path $out 'verify-pack-python.py'
    $probeCode = @'
import hashlib
import importlib.metadata as metadata
import pathlib
import sys
from packaging.requirements import Requirement
from packaging.version import Version

root = pathlib.Path(sys.argv[1])
expected = sys.argv[2].lower()
lock = root / "desktop/packaging/requirements-lock.txt"
checked = 0
for line in lock.read_text(encoding="utf-8-sig").splitlines():
    line = line.strip()
    if not line or line.startswith("#"):
        continue
    req = Requirement(line)
    if req.marker and not req.marker.evaluate():
        continue
    installed = Version(metadata.version(req.name))
    if not req.specifier.contains(installed, prereleases=True):
        raise SystemExit(f"Pack Python lock mismatch: {req.name} {installed}")
    checked += 1
if sys.version_info[:2] != (3, 13):
    raise SystemExit("Expected reviewed Python 3.13 pack interpreter")
dll = pathlib.Path(sys.base_prefix) / "python313.dll"
if hashlib.sha256(dll.read_bytes()).hexdigest() != expected:
    raise SystemExit("Base interpreter DLL pin mismatch")
print(f"PACK_PYTHON_LOCK_OK={checked} DLL_SHA256={expected}")
'@
    [IO.File]::WriteAllText($probe, $probeCode, [Text.UTF8Encoding]::new($false))
    $log = Join-Path $out 'pack-python-lock.log'
    Invoke-Phase 'Pack Python version and dependency pin' {
        & $python -I -B $probe $root $ExpectedRuntimePythonDllSha256 2>&1 | Out-File $log -Encoding utf8
    } $log
    $log = Join-Path $out 'pip-check.log'
    Invoke-Phase 'Pack Python dependency health' {
        & $python -I -B -m pip check 2>&1 | Out-File $log -Encoding utf8
    } $log

    # Restricted offline copies of previously downloaded dependency caches.
    $npmCache = Join-Path $out 'npm-cache'
    Copy-CacheDirectory (Join-Path $cache 'npm-cache\_cacache') (Join-Path $npmCache '_cacache')
    $env:NPM_CONFIG_CACHE = $npmCache
    $env:NPM_CONFIG_OFFLINE = 'true'
    $env:NPM_CONFIG_AUDIT = 'false'
    $env:NPM_CONFIG_FUND = 'false'
    $env:NPM_CONFIG_LOGS_MAX = '0'
    $cargoHome = Join-Path $out 'cargo-home'
    foreach ($folder in @('cache','index')) {
        Copy-CacheDirectory (Join-Path $cache "cargo-home\registry\$folder") (Join-Path $cargoHome "registry\$folder")
    }
    $env:CARGO_HOME = $cargoHome
    $env:CARGO_NET_OFFLINE = 'true'
    foreach ($folder in @('desktop\browser-component', 'desktop')) {
        $log = Join-Path $out ('npm-' + (Split-Path -Leaf $folder) + '.log')
        Invoke-Phase "Locked npm dependencies: $folder" {
            & npm.cmd ci --offline --prefix (Join-Path $root $folder) 2>&1 | Out-File $log -Encoding utf8
        } $log
    }
    $log = Join-Path $out 'cargo-dependencies.log'
    Invoke-Phase 'Locked Rust dependencies' {
        & cargo.exe fetch --locked --offline --manifest-path (Join-Path $root 'desktop\src-tauri\Cargo.toml') 2>&1 | Out-File $log -Encoding utf8
    } $log

    foreach ($entry in $pins.GetEnumerator()) {
        Copy-Pinned (Join-Path $cache $entry.Key) (Join-Path $out $entry.Key) $entry.Value
    }

    New-Item -ItemType Directory -Path $res,$native,(Join-Path $res 'licenses') | Out-Null
    Expand-Archive -LiteralPath (Join-Path $out 'python-embed.zip') -DestinationPath (Join-Path $res 'python')
    Expand-Archive -LiteralPath (Join-Path $out 'tunnel16.zip') -DestinationPath (Join-Path $res 'tunnel')
    Move-Item -LiteralPath (Join-Path $res 'tunnel\tunnel-client-runtime-cloudflared.exe') -Destination (Join-Path $res 'tunnel\tunnel-client.exe')
    Expand-Archive -LiteralPath (Join-Path $out 'node-22.16.0.zip') -DestinationPath (Join-Path $out 'node-expanded')
    $nodeSource = Join-Path $out 'node-expanded\node-v22.16.0-win-x64'
    Copy-Pinned (Join-Path $nodeSource 'node.exe') (Join-Path $res 'node.exe') 'c5ff4c736112dd483c750fd4149d30c8a116db1a49b8b3ec88be4b65e6c86c19'
    $nodeTarget = Join-Path $res 'node-runtime'
    New-Item -ItemType Directory -Path $nodeTarget | Out-Null
    Get-ChildItem -LiteralPath $nodeSource | Where-Object Name -ne 'node.exe' | Copy-Item -Destination $nodeTarget -Recurse
    $sdk = Join-Path $out 'webview2-sdk'
    Expand-Archive -LiteralPath (Join-Path $out 'webview2.zip') -DestinationPath $sdk
    Copy-Item -LiteralPath (Join-Path $sdk 'build\native\x64\WebView2Loader.dll') -Destination (Join-Path $native 'WebView2Loader.dll')
    Copy-Item -LiteralPath (Join-Path $sdk 'LICENSE.txt') -Destination (Join-Path $res 'licenses\MICROSOFT-WEBVIEW2-LICENSE.txt')
    Copy-Item -LiteralPath (Join-Path $sdk 'NOTICE.txt') -Destination (Join-Path $res 'licenses\MICROSOFT-WEBVIEW2-NOTICE.txt')

    $log = Join-Path $out 'mode-stage.log'
    Invoke-Phase 'Pinned Desktop-only Mode Engine stage' {
        & $python -E -B -s (Join-Path $PSScriptRoot 'stage_desktop_only_mode_engine.py') stage --source $mode --expected-manifest-sha256 $modePin --destination (Join-Path $res 'mode-engine') 2>&1 | Out-File $log -Encoding utf8
    } $log
    New-Item -ItemType Directory -Force -Path (Join-Path $res '.provider_envs\browser'),(Join-Path $res 'provider-assets\config') | Out-Null
    Copy-Item -LiteralPath (Join-Path $root 'desktop\browser-component\node_modules') -Destination (Join-Path $res '.provider_envs\browser') -Recurse
    Copy-Item -LiteralPath (Join-Path $root 'provider_manifests\browser-playwright.json') -Destination (Join-Path $res 'browser-playwright.json')
    Copy-Item -LiteralPath (Join-Path $root 'CHAGENT.md') -Destination (Join-Path $res 'CHAGENT.md')
    foreach ($folder in @('provider_manifests','provider_specs','providers')) {
        $dest = Join-Path $res "provider-assets\$folder"
        New-Item -ItemType Directory -Path $dest | Out-Null
        Get-ChildItem -LiteralPath (Join-Path $root $folder) -File |
            Where-Object { $_.Extension -in @('.json','.txt','.py','.mjs') -and $_.Name -notlike '*.local.*' } |
            Copy-Item -Destination $dest
    }
    $discovery = Join-Path $res 'provider-assets\discovery_manifests'
    New-Item -ItemType Directory -Path $discovery | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $root 'discovery_manifests') -Filter '*.json' -File | Copy-Item -Destination $discovery
    Copy-Item -LiteralPath (Join-Path $root 'config\skill-library.json') -Destination (Join-Path $res 'provider-assets\config\skill-library.json')
    Copy-Item -LiteralPath (Join-Path $root 'provider_patches') -Destination (Join-Path $res 'provider-assets') -Recurse
    $log = Join-Path $out 'provider-policy.log'
    Invoke-Phase 'Provider policy import closure' {
        & $python -E -B -s (Join-Path $PSScriptRoot 'stage_provider_policy.py') --project-root $root --resources $res 2>&1 | Out-File $log -Encoding utf8
    } $log
    $log = Join-Path $out 'skill-library-wheel.log'
    Invoke-Phase 'Pinned Skill Library wheel' {
        & $python -E -B -s (Join-Path $PSScriptRoot 'prepare_skill_library.py') --wheel $wheelPath --resources $res 2>&1 | Out-File $log -Encoding utf8
    } $log
    $log = Join-Path $out 'licenses.log'
    Invoke-Phase 'Dependency license inventory' {
        & $python -E -B -s (Join-Path $PSScriptRoot 'licenses.py') --output (Join-Path $res 'licenses') --cargo-lock (Join-Path $root 'desktop\src-tauri\Cargo.lock') --cargo-home $cargoHome 2>&1 | Out-File $log -Encoding utf8
    } $log
    Copy-Item -LiteralPath (Join-Path $root 'LICENSE') -Destination (Join-Path $res 'licenses\PLA-APACHE-2.0-LICENSE.txt')
    foreach ($entry in $licensePins.GetEnumerator()) {
        Copy-Pinned (Join-Path $licenseRoot $entry.Key) (Join-Path $res "licenses\$($entry.Key)") $entry.Value
    }

    # Always compile from this checkout into brand-new paths; never import old Runtime binaries.
    $frozen = Join-Path $out 'frozen\pla-runtime'
    $log = Join-Path $out 'runtime-build.log'
    Invoke-Phase 'Fresh frozen Runtime' {
        & $python -I -B -m PyInstaller --noconfirm --workpath (Join-Path $out 'freeze') --distpath (Join-Path $out 'frozen') (Join-Path $PSScriptRoot 'runtime.spec') 2>&1 | Out-File $log -Encoding utf8
    } $log
    if (Test-Path -LiteralPath (Join-Path $res 'runtime')) { throw 'Unexpected existing Runtime' }
    Copy-Item -LiteralPath $frozen -Destination (Join-Path $res 'runtime') -Recurse
    Require-Sha (Join-Path $res 'runtime\_internal\python313.dll') $ExpectedRuntimePythonDllSha256
    if (@(Get-ChildItem -LiteralPath (Join-Path $res 'runtime') -Recurse -File | Where-Object Name -in @('python311.dll','python314.dll')).Count) {
        throw 'Unexpected Python DLL inside frozen Runtime'
    }
    $log = Join-Path $out 'packaged-mcp.log'
    Invoke-Phase 'Packaged frozen MCP acceptance' {
        & $python -E -B -s (Join-Path $root 'desktop\verification\packaged_mcp.py') --resources $res --report $report --browser 2>&1 | Out-File $log -Encoding utf8
    } $log

    & $python -E -B -s $verifier resources --root $root --source-snapshot $sourceEvidence --archive-root $cache --mode-source $mode --report $report --evidence $resourceEvidence --expected-runtime-python-dll-sha256 $ExpectedRuntimePythonDllSha256 --frozen $frozen
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $resourceEvidence -PathType Leaf)) { throw 'Formal resource evidence failed' }
    if ((& git.exe -C $root rev-parse HEAD).Trim() -ne $ExpectedSourceCommit -or @(& git.exe -C $root status --porcelain --untracked-files=normal).Count -ne 0) {
        throw 'Source changed during preparation'
    }
    # Not a publication or signing authorization. Only the separate reviewed gate may promote.
    $completion = [ordered]@{
        schema = 1
        source_commit = $head
        preparation_complete = $true
        publishable = $false
        signing_authorized = $false
        source_snapshot_sha256 = (Digest $sourceEvidence)
        resource_evidence_sha256 = (Digest $resourceEvidence)
        packaged_mcp_report_sha256 = (Digest $report)
        runtime_sha256 = (Digest (Join-Path $res 'runtime\pla-runtime.exe'))
        runtime_python_dll_sha256 = $ExpectedRuntimePythonDllSha256.ToLowerInvariant()
        mode_source_manifest_sha256 = $modePin
        skill_library_wheel_sha256 = $wheelPin
        archive_sha256 = $pins
    }
    [IO.File]::WriteAllText((Join-Path $out 'preparation-manifest.json'), ($completion | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))
    Write-Output "Fresh stable resource preparation complete (not signed or publishable): $out"
} finally {
    Set-Location -LiteralPath $oldLocation
    $env:PATH = $oldPath
    foreach ($n in $envNames) { [Environment]::SetEnvironmentVariable($n, $oldEnv[$n], 'Process') }
}
