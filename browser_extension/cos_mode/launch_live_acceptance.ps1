# Phase 5: verify the single-extension artifact and optionally open an isolated
# Chrome profile. Loading extensions, pairing, login and starting Goal are
# deliberately left to the user. Never run this against the production profile.
[CmdletBinding()]
param([switch]$Launch, [switch]$LegacyStage5)
$ErrorActionPreference = 'Stop'
if (-not $LegacyStage5) {
    throw 'Historical phase 5 launcher. See BACKEND_INTEGRATION.md for phase 6; use -LegacyStage5 only to reproduce the previous fixture.'
}
$stage = Join-Path (Split-Path -Parent $PSScriptRoot) 'build\cos-mode-single-stage-5-v2156'
$stage = (Resolve-Path -LiteralPath $stage).Path
$manifest = Get-Content -LiteralPath (Join-Path $stage 'PLA_COS_SINGLE_STAGE.json') -Raw | ConvertFrom-Json
if ($manifest.upstream_version -ne '2.1.56' -or
    $manifest.upstream_commit -ne 'ebbf2ba70da9ff79e6e98af772acf7556b36f907' -or
    $manifest.backend_patched -ne $false -or $manifest.extension_count -ne 1 -or
    $manifest.cross_extension_transport -ne $false -or $manifest.legacy_driver_loaded -ne $false -or
    $manifest.pla_extension_id -ne 'idkmjhpfmbbhkopfhijahbigpdbfacea') {
    throw 'Unexpected acceptance build metadata.'
}

function Verify-Artifact([string]$Root, $Hashes) {
    $expected = @($Hashes.PSObject.Properties)
    $files = @(Get-ChildItem -LiteralPath $Root -Recurse -File -Force)
    if ($files.Count -ne $expected.Count -or $expected.Count -eq 0) {
        throw "Unexpected file count: $Root"
    }
    foreach ($entry in $expected) {
        $path = [IO.Path]::GetFullPath((Join-Path $Root ($entry.Name.Replace('/', '\'))))
        if (-not $path.StartsWith($Root + '\', [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Artifact path escaped its directory.'
        }
        $item = Get-Item -LiteralPath $path
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Unexpected artifact type: $($entry.Name)"
        }
        if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $entry.Value) {
            throw "Artifact hash mismatch: $($entry.Name)"
        }
    }
    return $files.Count
}

$pla = Join-Path $stage 'extension'
$plaCount = Verify-Artifact $pla $manifest.sha256
$pm = Get-Content -LiteralPath (Join-Path $pla 'manifest.json') -Raw | ConvertFrom-Json
if ($pm.version -ne '2.1.56' -or $pm.PSObject.Properties.Name -contains 'externally_connectable' -or
    $pm.background.type -ne 'module' -or -not $pm.key) {
    throw 'Unexpected extension version, single worker or PLA identity.'
}
$sha = [Security.Cryptography.SHA256]::Create()
try {
    $digest = $sha.ComputeHash([Convert]::FromBase64String($pm.key))
    $id = -join @(foreach ($byte in $digest[0..15]) {
        [char](97 + ($byte -shr 4)); [char](97 + ($byte -band 15))
    })
} finally { $sha.Dispose() }
if ($id -ne $manifest.pla_extension_id) { throw 'PLA manifest key mismatch.' }
$hello = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/hello' -TimeoutSec 4
if ($hello.app -ne 'chat-on-steroids' -or $hello.version -ne $manifest.upstream_version -or
    $hello.bridge -ne 15 -or $hello.disconnected -eq $true) {
    throw 'The running CoS desktop is not the expected reachable 2.1.56 bridge.'
}

$chrome = @(
    (Join-Path $env:ProgramFiles 'Google\Chrome\Application\chrome.exe'),
    (Join-Path ${env:ProgramFiles(x86)} 'Google\Chrome\Application\chrome.exe'),
    (Join-Path $env:LOCALAPPDATA 'Google\Chrome\Application\chrome.exe')
) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
if (-not $chrome) { throw 'Chrome executable not found in standard locations.' }
$profile = Join-Path $env:LOCALAPPDATA 'PLA-CoS-Live-Acceptance\Chrome-Single-2.1.56'
Write-Output "Artifact verification: one PLA extension, $plaCount files."
Write-Output "Desktop: CoS $($hello.version), bridge $($hello.bridge)."
Write-Output "Test profile: $profile"
Write-Output "Test profile previously created: $(Test-Path -LiteralPath $profile)"
Write-Output "Load unpacked (only this directory): $pla"
if ($Launch) {
    # Reuse one dedicated profile. No Chrome remote debugging, copied cookies,
    # automatic extension loading, pairing tokens, or ChatGPT navigation.
    Start-Process -FilePath $chrome -ArgumentList @(
        "--user-data-dir=`"$profile`"", '--disable-sync', '--no-first-run',
        '--no-default-browser-check', '--new-window', 'chrome://extensions/'
    )
    Write-Output 'Requested dedicated Chrome extensions window. No extensions were installed by this script.'
} else {
    Write-Output 'Preflight only. Use -Launch to request the dedicated extensions window.'
}
