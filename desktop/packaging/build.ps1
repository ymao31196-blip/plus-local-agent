[CmdletBinding()]
param(
    [string]$Python = "python.exe",
    [string]$ToolchainBin = "",
    [string]$SkillLibrarySource = "",
    [string]$SkillLibraryWheel = "",
    [string]$ModeEngineResource = "",
    [switch]$SkipRuntime,
    [switch]$SkipAcceptance,
    [string]$UpdaterPublicKeyFile = "",
    [switch]$LocalSignedTest,
    [switch]$LocalModeCandidate,
    [switch]$LocalTestOnly,
    [switch]$IsolatedModeWorkspace,
    [switch]$InheritR5WindowsIdentity,
    [switch]$ModePreflightOnly,
    [ValidatePattern('^[0-9a-fA-F]{64}$')][string]$ExpectedModeManifestSha256,
    [ValidatePattern('^[a-z0-9][a-z0-9-]{0,63}$')][string]$LocalCandidateLabel = "",
    [ValidateRange(1,16)][int]$CargoJobs = 2
)
$ErrorActionPreference = "Stop"
$projectRoot = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot "..\.."))
$snapshotMarker = Join-Path $projectRoot ".pla-r5-build-workspace.json"
if ($InheritR5WindowsIdentity -and -not $IsolatedModeWorkspace) {
    throw "-InheritR5WindowsIdentity is only supported for a new private isolated R5 snapshot."
}
if ($IsolatedModeWorkspace) {
    if (-not $LocalModeCandidate -or -not $LocalCandidateLabel -or -not $ModeEngineResource -or
        -not $ExpectedModeManifestSha256 -or -not $SkillLibraryWheel -or $SkillLibrarySource -or
        $SkipRuntime -or $SkipAcceptance -or $LocalSignedTest -or $UpdaterPublicKeyFile) {
        throw "Isolated R5 requires a labelled pinned local mode pair, reviewed wheel, full acceptance and no signing."
    }
    if (Test-Path -LiteralPath $snapshotMarker) { throw "Cannot recursively snapshot a private build workspace." }
    $candidate = (Resolve-Path -LiteralPath $ModeEngineResource).Path
    $wheel = (Resolve-Path -LiteralPath $SkillLibraryWheel).Path
    $manifest = Join-Path $candidate "PLA_COS_BACKEND_STAGE.json"
    $metadata = Get-Content -LiteralPath $manifest -Raw -Encoding UTF8 | ConvertFrom-Json
    if ((Get-FileHash -LiteralPath $manifest -Algorithm SHA256).Hash -ne $ExpectedModeManifestSha256 -or
        $metadata.ui_revision -ne "pla-ui-5" -or $metadata.r5_pair_protocol -ne 16 -or
        $metadata.r5_finish_state_version -ne 1 -or $metadata.r5_finish_receipt_gate -ne 1) {
        throw "Isolated build requires the pinned R5 protocol-16 receipt-gated pair."
    }
    $snapshotArgs = @("--label", $LocalCandidateLabel, "--wheel", $wheel)
    if ($InheritR5WindowsIdentity) {
        $originalR5 = (-not $metadata.r5_tool_receipt_repair -and $ExpectedModeManifestSha256 -eq "61e0d23fb48adee7a182e5290fe73ce385d53bff82fa236848bb3ae10f65864f")
        $repairedR5 = ($metadata.r5_tool_receipt_repair -eq 2 -and $ExpectedModeManifestSha256 -eq "385c9b669a4314bf786de4478b351bb4f69741850281e19774fc682a9df1bb62")
        $displayR5 = ($metadata.r5_tool_receipt_repair -eq 2 -and $metadata.r5_display_ownership -eq 1 -and $metadata.r5_display_ownership_delivery -eq 2 -and $ExpectedModeManifestSha256 -eq "aa241fc645d39f0e63e5f80a8c98ae0ae4da1de18d97d666c4a136e4cba6fab6")
        $pageIsolationR5 = ($metadata.r5_tool_receipt_repair -eq 2 -and $metadata.r5_display_ownership -eq 1 -and $metadata.r5_display_ownership_delivery -eq 2 -and $metadata.r5_page_isolation -eq 1 -and $ExpectedModeManifestSha256 -eq "77a5a7abafa1984d6bf483cf476951e3308fd83fb63ed1a3ad80f1a385447f42")
        $observerLifecycleR5 = ($metadata.r5_tool_receipt_repair -eq 2 -and $metadata.r5_display_ownership -eq 1 -and $metadata.r5_display_ownership_delivery -eq 2 -and $metadata.r5_page_isolation -eq 1 -and $metadata.r5_goal_retry_guard -eq 1 -and $metadata.r5_observer_lifecycle -eq 1 -and $ExpectedModeManifestSha256 -eq "e937d7fe92d5b5e2623c158110f5a279f82b484e5a35d1dd55b8d7187d9e76a9")
        $receiptIsolationR5 = ($metadata.r5_tool_receipt_repair -eq 2 -and $metadata.r5_display_ownership -eq 1 -and $metadata.r5_display_ownership_delivery -eq 2 -and $metadata.r5_page_isolation -eq 1 -and $metadata.r5_goal_retry_guard -eq 1 -and $metadata.r5_observer_lifecycle -eq 1 -and $metadata.r5_goal_receipt_isolation -eq 1 -and $ExpectedModeManifestSha256 -eq "be411fe7c9b9b08b0122c2f565efdb726285b7876267baf011beb6bec0c28228")
        if ($metadata.r5_human_pause -ne 2 -or $metadata.r5_tool_receipt_display -ne 1 -or
            (-not $originalR5 -and -not $repairedR5 -and -not $displayR5 -and -not $pageIsolationR5 -and -not $observerLifecycleR5 -and -not $receiptIsolationR5)) {
            throw "The reviewed Windows identity overlay is locked to the unified R5 delivery pair."
        }
        if ($ModePreflightOnly) { $snapshotArgs += "--no-cache" }
        if ($repairedR5) { $snapshotArgs += "--receipt-repair" }
        if ($displayR5) { $snapshotArgs += "--display-delivery" }
        if ($pageIsolationR5) { $snapshotArgs += "--page-isolation" }
        if ($observerLifecycleR5) { $snapshotArgs += "--observer-lifecycle" }
        if ($receiptIsolationR5) { $snapshotArgs += "--receipt-isolation" }
        $snapshot = & $Python (Join-Path $PSScriptRoot "prepare_r5_unified_windows_workspace.py") @snapshotArgs
    } else {
        if (-not $ModePreflightOnly) { $snapshotArgs += "--copy-cache" }
        $snapshot = & $Python (Join-Path $PSScriptRoot "prepare_r5_build_workspace.py") @snapshotArgs
    }
    if ($LASTEXITCODE -ne 0 -or -not $snapshot) { throw "Private R5 source snapshot failed; shared worktree was not modified." }
    $snapshot = (Resolve-Path -LiteralPath ([string]$snapshot)).Path
    $owned = [IO.Path]::GetFullPath((Join-Path $projectRoot ".desktop-build\r5-ws")) + [IO.Path]::DirectorySeparatorChar
    if (-not $snapshot.StartsWith($owned, [StringComparison]::OrdinalIgnoreCase)) { throw "Unexpected private build root." }
    Write-Output "Private R5 build workspace: $snapshot"
    $forward = @{}
    foreach ($name in $PSBoundParameters.Keys) { $forward[$name] = $PSBoundParameters[$name] }
    $forward.Remove("IsolatedModeWorkspace")
    $forward.Remove("InheritR5WindowsIdentity")
    $forward["ModeEngineResource"] = $candidate
    $forward["SkillLibraryWheel"] = Join-Path $snapshot ("desktop\packaging\reviewed\" + (Split-Path -Leaf $wheel))
    if ($ToolchainBin) { $forward["ToolchainBin"] = (Resolve-Path -LiteralPath $ToolchainBin).Path }
    if ($Python -and (Test-Path -LiteralPath $Python -PathType Leaf)) { $forward["Python"] = (Resolve-Path -LiteralPath $Python).Path }
    & (Join-Path $snapshot "desktop\packaging\build.ps1") @forward
    return
}
$isolatedSnapshot = $null
if (Test-Path -LiteralPath $snapshotMarker -PathType Leaf) {
    $isolatedSnapshot = Get-Content -LiteralPath $snapshotMarker -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($isolatedSnapshot.schema -ne 1 -or $isolatedSnapshot.publishable -ne $false -or
        -not $LocalModeCandidate -or $LocalCandidateLabel -ne $isolatedSnapshot.label -or
        -not $ExpectedModeManifestSha256 -or -not $SkillLibraryWheel -or $SkillLibrarySource) {
        throw "Private source snapshot is only for its pinned labelled unsigned local candidate."
    }
}
# Labelled local candidates get their own build cache, logs, Python environment,
# downloaded archives and Cargo target. This keeps an in-flight candidate from
# overwriting the shared .desktop-build evidence or the existing Desktop target.
$buildRoot = if ($LocalCandidateLabel) {
    Join-Path $projectRoot (".desktop-build\candidate-" + $LocalCandidateLabel)
} else {
    Join-Path $projectRoot ".desktop-build"
}
$resources = Join-Path $projectRoot "desktop\src-tauri\resources"
$preservedModeEngineManifestSha256 = $null
$preservedModeEngineTreeSha256 = $null
$preservedModeEngineUiRevision = $null
function Get-DirectorySha256([string]$Directory) {
    $root = (Resolve-Path -LiteralPath $Directory).Path.TrimEnd([char[]]@([char]92, [char]47))
    $files = @(Get-ChildItem -LiteralPath $root -Recurse -Force -File | Sort-Object FullName)
    $entries = foreach ($file in $files) {
        if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Refusing to hash a linked file in preserved build resource: $($file.FullName)" }
        $relative = $file.FullName.Substring($root.Length).TrimStart([char[]]@([char]92, [char]47)).Replace([string][char]92, '/')
        "$relative`t$((Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant())"
    }
    $payload = [Text.Encoding]::UTF8.GetBytes(($entries -join "`n"))
    $sha = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($sha.ComputeHash($payload)).Replace('-', '').ToLowerInvariant() }
    finally { $sha.Dispose() }
}
function New-ResourceManifest([string]$Directory, [string]$Destination) {
    $root = (Resolve-Path -LiteralPath $Directory).Path.TrimEnd([char[]]@([char]92, [char]47))
    $all = @(Get-ChildItem -LiteralPath $root -Recurse -Force)
    foreach ($item in $all) {
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Refusing to package a linked resource: $($item.FullName)"
        }
    }
    $files = @($all | Where-Object { -not $_.PSIsContainer } | Sort-Object FullName)
    $entries = foreach ($file in $files) {
        $relative = $file.FullName.Substring($root.Length).TrimStart([char[]]@([char]92, [char]47)).Replace([string][char]92, '/')
        [ordered]@{
            path = $relative
            size_bytes = [long]$file.Length
            sha256 = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    }
    $manifest = [ordered]@{
        schema_version = 1
        resource_root = 'desktop/src-tauri/resources'
        tree_sha256 = Get-DirectorySha256 $Directory
        file_count = $files.Count
        total_bytes = [long](($files | Measure-Object -Property Length -Sum).Sum)
        files = @($entries)
    }
    $manifest | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $Destination -Encoding utf8
    return $manifest
}
if ($ModeEngineResource) {
    $ModeEngineResource = (Resolve-Path -LiteralPath $ModeEngineResource).Path
    if ($SkipRuntime) { throw "A mode-engine candidate requires rebuilding the desktop runtime; do not use -SkipRuntime." }
} elseif (Test-Path -LiteralPath (Join-Path $resources "mode-engine")) {
    if (-not $LocalTestOnly) {
        throw "A generated mode-engine resource exists; explicitly select it with -ModeEngineResource or move it out of the build resources before a normal build."
    }
    $preservedModeManifest = Join-Path $resources "mode-engine\PLA_COS_BACKEND_STAGE.json"
    if (-not (Test-Path -LiteralPath $preservedModeManifest -PathType Leaf)) {
        throw "Local-test-only build cannot preserve an unmanifested mode-engine resource. Nothing was overwritten."
    }
    $preservedModeMetadata = Get-Content -LiteralPath $preservedModeManifest -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($preservedModeMetadata.status -ne "portable_candidate_not_installed" -or
        [string]::IsNullOrWhiteSpace([string]$preservedModeMetadata.upstream_commit)) {
        throw "Existing mode-engine resource does not have a recognized portable-candidate manifest. Nothing was overwritten."
    }
    $preservedModeEngineManifestSha256 = (Get-FileHash -LiteralPath $preservedModeManifest -Algorithm SHA256).Hash.ToLowerInvariant()
    $preservedModeEngineTreeSha256 = Get-DirectorySha256 (Join-Path $resources "mode-engine")
    $preservedModeEngineUiRevision = [string]$preservedModeMetadata.ui_revision
    Write-Host "Preserving existing mode-engine resource unchanged for local-test-only candidate ($preservedModeEngineUiRevision, manifest $preservedModeEngineManifestSha256, tree $preservedModeEngineTreeSha256)." -ForegroundColor Yellow
}
$tauriConfig = Get-Content -LiteralPath (Join-Path $projectRoot "desktop\src-tauri\tauri.conf.json") -Raw | ConvertFrom-Json
$requiredIcons = @("icons/32x32.png", "icons/128x128.png", "icons/128x128@2x.png", "icons/icon.icns", "icons/icon.ico")
$configuredIcons = @($tauriConfig.bundle.icon)
foreach ($icon in $requiredIcons) {
    if ($configuredIcons -notcontains $icon) {
        throw "Tauri bundle.icon is missing required asset '$icon'; refusing to build an installer with a default application icon."
    }
    if (-not (Test-Path -LiteralPath (Join-Path $projectRoot "desktop\src-tauri\$icon") -PathType Leaf)) {
        throw "Configured application icon asset is missing: $icon"
    }
}
$originalDirectory = Get-Location
$originalPath = $env:PATH
$originalUpdaterKey = $env:PLA_UPDATER_PUBLIC_KEY
$originalCargoBuildJobs = $env:CARGO_BUILD_JOBS
$originalCargoTargetDir = $env:CARGO_TARGET_DIR
$originalE2EPython = $env:PLA_E2E_PYTHON
$useSignedUpdater = -not [string]::IsNullOrWhiteSpace($UpdaterPublicKeyFile)
if ($LocalTestOnly) {
    if ($LocalModeCandidate -or $LocalSignedTest -or $useSignedUpdater -or $ModeEngineResource -or
        $SkipRuntime -or $SkipAcceptance -or -not $LocalCandidateLabel) {
        throw "-LocalTestOnly requires a unique -LocalCandidateLabel, full Runtime/acceptance rebuild, no mode override and no signing."
    }
}
if ($LocalModeCandidate -and (-not $ModeEngineResource -or $LocalSignedTest -or $useSignedUpdater -or $SkipAcceptance)) {
    throw "-LocalModeCandidate requires an explicit mode resource, all acceptance checks, and no signing options."
}
if ($LocalCandidateLabel -and -not ($LocalModeCandidate -or $LocalTestOnly)) {
    throw "-LocalCandidateLabel requires -LocalModeCandidate or -LocalTestOnly."
}
if (($ModePreflightOnly -or $ExpectedModeManifestSha256) -and (-not $ModeEngineResource -or -not $LocalModeCandidate)) {
    throw "Mode preflight and manifest pin require an explicit local mode candidate."
}
if ($ModeEngineResource) {
    $selectedManifestPath = Join-Path $ModeEngineResource "PLA_COS_BACKEND_STAGE.json"
    $selectedModeHash = (Get-FileHash -LiteralPath $selectedManifestPath -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($ExpectedModeManifestSha256 -and $selectedModeHash -ne $ExpectedModeManifestSha256) {
        throw "Selected mode candidate manifest differs from the requested pin."
    }
    $selectedModeMetadata = Get-Content -LiteralPath $selectedManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($selectedModeMetadata.ui_revision -eq "pla-ui-5") {
        if (-not $LocalModeCandidate -or $selectedModeMetadata.r5_pair_protocol -ne 16 -or $selectedModeMetadata.r5_finish_state_version -ne 1 -or $selectedModeMetadata.r5_finish_receipt_gate -ne 1) {
            throw "R5 requires the paired protocol 16 resource, Finish receipt gate 1 and -LocalModeCandidate."
        }
        if ($selectedModeMetadata.r5_human_pause -and $selectedModeMetadata.r5_human_pause -ne 2) {
            throw "R5 human-pause packaging requires the reviewed delivery version 2."
        }
        $verifyArgs = @("--resource", $ModeEngineResource, "--expected", $ModeEngineResource, "--check-shared-source")
        if ($ModePreflightOnly -and $isolatedSnapshot) { $verifyArgs += "--source-only" }
        & $Python (Join-Path $projectRoot "browser_extension\cos_mode\verify_mode_ui_delivery.py") @verifyArgs
        if ($LASTEXITCODE -ne 0) { throw "R5 resource or shared source verification failed." }
        if ($selectedModeMetadata.r5_display_ownership) {
            $isPageIsolation = ($selectedModeMetadata.r5_page_isolation -eq 1 -and $selectedModeHash -eq "77a5a7abafa1984d6bf483cf476951e3308fd83fb63ed1a3ad80f1a385447f42")
            $isObserverLifecycle = ($selectedModeMetadata.r5_observer_lifecycle -eq 1 -and $selectedModeMetadata.r5_goal_retry_guard -eq 1 -and $selectedModeMetadata.r5_page_isolation -eq 1 -and $selectedModeHash -eq "e937d7fe92d5b5e2623c158110f5a279f82b484e5a35d1dd55b8d7187d9e76a9")
            $isReceiptIsolation = ($selectedModeMetadata.r5_observer_lifecycle -eq 1 -and $selectedModeMetadata.r5_goal_retry_guard -eq 1 -and $selectedModeMetadata.r5_page_isolation -eq 1 -and $selectedModeMetadata.r5_goal_receipt_isolation -eq 1 -and $selectedModeHash -eq "be411fe7c9b9b08b0122c2f565efdb726285b7876267baf011beb6bec0c28228")
            if ($selectedModeMetadata.r5_display_ownership_delivery -ne 2 -or ($selectedModeHash -ne "aa241fc645d39f0e63e5f80a8c98ae0ae4da1de18d97d666c4a136e4cba6fab6" -and -not $isPageIsolation -and -not $isObserverLifecycle -and -not $isReceiptIsolation)) { throw "Only the pinned reviewed R5 display/page isolation/observer delivery is eligible for packaging." }
            & $Python (Join-Path $projectRoot "browser_extension\cos_mode\stage_display_ownership_delivery_r5.py") --verify-resource $ModeEngineResource
            if ($LASTEXITCODE -ne 0) { throw "R5 display delivery source verification failed." }
            if ($isReceiptIsolation) {
                & $Python (Join-Path $projectRoot "browser_extension\cos_mode\stage_goal_receipt_isolation_r5.py") --verify-resource $ModeEngineResource --lineage-root (Split-Path $ModeEngineResource -Parent)
                if ($LASTEXITCODE -ne 0) { throw "R5 receipt isolation source/resource verification failed." }
            } elseif ($isObserverLifecycle) {
                & $Python (Join-Path $projectRoot "browser_extension\cos_mode\stage_goal_observer_delivery_r5.py") --verify-resource $ModeEngineResource --lineage-root (Split-Path $ModeEngineResource -Parent)
                if ($LASTEXITCODE -ne 0) { throw "R5 observer lifecycle and retry guard source/resource verification failed." }
            } elseif ($isPageIsolation) {
                $parentMode = Join-Path (Split-Path $ModeEngineResource -Parent) "cos-mode-r5-display-ownership-v4"
                & $Python (Join-Path $projectRoot "browser_extension\cos_mode\test_page_isolation_regressions_r5.py") --candidate $ModeEngineResource --verify-parent $parentMode
                if ($LASTEXITCODE -ne 0) { throw "R5 page isolation source/resource verification failed." }
            }
        }
        $generatedMode = Join-Path $resources "mode-engine"
        if (Test-Path -LiteralPath $generatedMode) {
            $generatedManifest = Join-Path $generatedMode "PLA_COS_BACKEND_STAGE.json"
            if (-not (Test-Path -LiteralPath $generatedManifest -PathType Leaf) -or
                (Get-FileHash -LiteralPath $generatedManifest -Algorithm SHA256).Hash -ne $selectedModeHash) {
                throw "Generated mode-engine differs from selected R5 pair; preserve it outside resources after coordinating the shared workspace. Nothing was overwritten."
            }
            if ($ModePreflightOnly) {
                & $Python (Join-Path $projectRoot "browser_extension\cos_mode\verify_mode_ui_delivery.py") --resource $generatedMode --expected $ModeEngineResource
                if ($LASTEXITCODE -ne 0) { throw "Existing generated R5 resource failed exact inventory verification." }
            }
        }
    }
}
if ($LocalCandidateLabel) {
    $labelledReleaseRoot = Join-Path $projectRoot ("dist\desktop-local-" + $LocalCandidateLabel)
    if (Test-Path -LiteralPath $labelledReleaseRoot) {
        throw "The labelled candidate output already exists; choose a new label rather than replacing another build."
    }
}
if ($LocalSignedTest -and -not $useSignedUpdater) {
    throw "-LocalSignedTest requires a signing public key file; unsigned builds are already available."
}
# Preflight the exact CLI that patches the Tauri binary. CLI 2.8.x expects
# a .taubndl PE section; Rust Tauri 2.12.x emits a different token. Catch
# stale or unsynchronized npm lockfiles BEFORE expensive runtime work.
$npmManifest = Get-Content -LiteralPath (Join-Path $projectRoot "desktop\package.json") -Raw | ConvertFrom-Json
$cliRequested = [string]$npmManifest.devDependencies.'@tauri-apps/cli'
# npm lockfile v3 contains a legal empty-string key under "packages".
# Windows PowerShell 5.1 ConvertFrom-Json rejects empty property names, so
# use the already-required Python JSON parser for this single lookup.
$lockPath = Join-Path $projectRoot "desktop\package-lock.json"
$cliLocked = & $Python -c "import json,sys; print(json.load(open(sys.argv[1],encoding='utf-8-sig'))['packages']['node_modules/@tauri-apps/cli']['version'])" $lockPath
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($cliLocked)) {
    throw "Unable to read the locked Tauri CLI version from package-lock.json."
}
if ($cliRequested -ne "2.12.2" -or $cliLocked -ne $cliRequested) {
    throw "Incompatible Tauri CLI or stale npm lockfile. From desktop, run: npm.cmd install --save-dev --save-exact @tauri-apps/cli@2.12.2"
}
if ($ModePreflightOnly) {
    if ($selectedModeMetadata.ui_revision -ne "pla-ui-5") { throw "Mode preflight currently requires R5." }
    if ($isolatedSnapshot) {
        if ((Get-FileHash -LiteralPath $SkillLibraryWheel -Algorithm SHA256).Hash -ne $isolatedSnapshot.wheel_sha256) { throw "Private reviewed Wheel changed." }
        Write-Output "Private staging target: $(Join-Path $resources 'mode-engine')"
        Write-Output "Private Cargo target: $(Join-Path $projectRoot 'desktop\src-tauri\target')"
    }
    Write-Output "R5 read-only preflight passed: $selectedModeHash"
    return
}
function Assert-Exit([string]$Phase) {
    if ($LASTEXITCODE -ne 0) { throw "$Phase failed with exit code $LASTEXITCODE; inspect build logs." }
}
function Invoke-LoggedNative([string]$Phase, [scriptblock]$Command) {
    # Windows PowerShell 5.1 converts native stderr into non-terminating
    # NativeCommandError records. With the script's global Stop preference,
    # normal pip/npm/cargo diagnostics could abort before exit-code checking.
    # Scope Continue to the native invocation only; restore Stop afterward.
    $previousPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        # Run in this scope so LASTEXITCODE is the actual native child status.
        . $Command
        $exitCode = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($null -eq $exitCode -or $exitCode -ne 0) {
        throw "$Phase failed with native exit code $exitCode; inspect the corresponding UTF-8 build log."
    }
}
function Get-VerifiedArchive([string]$Url, [string]$Name, [string]$Hash) {
    $archive = Join-Path $buildRoot $Name
    if (-not (Test-Path -LiteralPath $archive)) { Invoke-WebRequest -Uri $Url -OutFile $archive }
    if ((Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $Hash) {
        throw "Archive checksum mismatch: $Name. File preserved for investigation."
    }
    return $archive
}
function Get-VerifiedTextAsset([string]$Url, [string]$Destination, [string]$Hash) {
    if (-not (Test-Path -LiteralPath $Destination -PathType Leaf)) {
        Invoke-WebRequest -Uri $Url -OutFile $Destination
    }
    if ((Get-FileHash -LiteralPath $Destination -Algorithm SHA256).Hash -ne $Hash) {
        throw "Text asset checksum mismatch: $(Split-Path -Leaf $Destination). File preserved for investigation."
    }
    return $Destination
}
try {
    Set-Location -LiteralPath $projectRoot
    $buildStartedAt = Get-Date
    if ($isolatedSnapshot) {
        # Do not inherit a shared Cargo output location or acceptance Python.
        $env:CARGO_TARGET_DIR = Join-Path $projectRoot "desktop\src-tauri\target"
        $env:PLA_E2E_PYTHON = Join-Path $buildRoot "venv\Scripts\python.exe"
    } elseif ($LocalCandidateLabel) {
        # Keep the candidate's Tauri/NSIS output isolated from the installed or
        # previously built Desktop binaries in desktop/src-tauri/target.
        $env:CARGO_TARGET_DIR = Join-Path $buildRoot "cargo-target"
    }
    New-Item -ItemType Directory -Force -Path $buildRoot | Out-Null
    if ($isolatedSnapshot -and $isolatedSnapshot.r5_windows_identity) {
        if ($isolatedSnapshot.r5_windows_identity.candidate_manifest_sha256 -ne $ExpectedModeManifestSha256) {
            throw "Private Windows identity overlay does not match the selected R5 pair."
        }
        Invoke-LoggedNative "Private R5 Windows file identity acceptance" {
            & $Python (Join-Path $PSScriptRoot "test_r5_windows_identity_private.py") --workspace $projectRoot 2>&1 |
                Out-File -FilePath (Join-Path $buildRoot "r5-windows-identity.log") -Encoding utf8 -ErrorAction Stop
        }
    }
    # Signing is opt-in and fails closed. Never read or print the private key.
    Remove-Item Env:PLA_UPDATER_PUBLIC_KEY -ErrorAction SilentlyContinue
    if ($useSignedUpdater) {
        if (-not (Test-Path -LiteralPath $UpdaterPublicKeyFile -PathType Leaf)) {
            throw "Signed release requires a local Tauri public key file."
        }
        if (-not $env:TAURI_SIGNING_PRIVATE_KEY) {
            throw "Signed release requires TAURI_SIGNING_PRIVATE_KEY in the build environment."
        }
        $pubkey = [IO.File]::ReadAllText([IO.Path]::GetFullPath($UpdaterPublicKeyFile), [Text.Encoding]::UTF8).Trim()
        # Tauri CLI writes the public key as Base64-encoded minisign text.
        # The decoded text contains 'untrusted comment: minisign public key'
        # followed by the RW... key line. Do not confuse it with the raw
        # minisign format, and never expose the signing private key in logs.
        try {
            if ($pubkey.Length -lt 80 -or $pubkey.Length -gt 4096) {
                throw "Unexpected public key length"
            }
            $decodedPubkey = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($pubkey))
            if (-not $decodedPubkey.StartsWith("untrusted comment: minisign public key") -or
                $decodedPubkey -notmatch '(?m)^RW[A-Za-z0-9+/=]{40,}\r?$') {
                throw "Invalid minisign public key content"
            }
        } catch {
            throw "The supplied Tauri public key file is invalid: expected a Base64-encoded Tauri minisign public key."
        }
        $env:PLA_UPDATER_PUBLIC_KEY = $pubkey
        # Signed development checks may use a dirty worktree, but are isolated
        # from publishable release artifacts and visibly marked as test only.
        if (-not $LocalSignedTest) {
            & git diff --quiet HEAD --
            if ($LASTEXITCODE -ne 0 -or @(& git ls-files --others --exclude-standard).Count -gt 0) {
                throw "Signed release requires a clean reviewed Git worktree."
            }
        }
    }
    if ($ToolchainBin) { $env:PATH = "$ToolchainBin;$env:PATH" }
    # Rustup on Windows sometimes leaves the per-user cargo directory out of PATH.
    # Only use an existing trusted per-user toolchain; never change permanent PATH.
    if (-not (Get-Command cargo.exe -ErrorAction SilentlyContinue)) {
        $cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE ".cargo" }
        $cargoBin = Join-Path $cargoHome "bin"
        if (Test-Path -LiteralPath (Join-Path $cargoBin "cargo.exe") -PathType Leaf) {
            $env:PATH = "$cargoBin;$env:PATH"
        }
    }
    # Windows GNU builds need a complete MinGW binutils set, including
    # as.exe. The previously bundled toolchain may have been cleaned up.
    $mingwCandidates = @(
        (Join-Path $buildRoot "toolchain\mingw64\bin"),
        "C:\msys64\mingw64\bin"
    )
    $gnuToolsFound = ((Get-Command gcc.exe -ErrorAction SilentlyContinue) -and
                      (Get-Command as.exe -ErrorAction SilentlyContinue) -and
                      (Get-Command ld.exe -ErrorAction SilentlyContinue))
    if (-not $gnuToolsFound) {
        foreach ($mingwBin in $mingwCandidates) {
            if ((Test-Path -LiteralPath (Join-Path $mingwBin "gcc.exe") -PathType Leaf) -and
                (Test-Path -LiteralPath (Join-Path $mingwBin "as.exe") -PathType Leaf) -and
                (Test-Path -LiteralPath (Join-Path $mingwBin "ld.exe") -PathType Leaf)) {
                $env:PATH = "$mingwBin;$env:PATH"
                break
            }
        }
    }
    if (-not (Get-Command cargo.exe -ErrorAction SilentlyContinue)) {
        throw "Cargo not found. Install the Rust toolchain or specify -ToolchainBin; expected per-user location: %USERPROFILE%\.cargo\bin."
    }
    if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
        throw "npm.cmd not found. Install Node.js or specify the directory with -ToolchainBin."
    }
    # Install locked Playwright dependencies before the real-Edge Skill UI
    # smoke test. Clean CI runners have no developer node_modules cache.
    Invoke-LoggedNative "Pinned browser component" {
        & npm.cmd ci --prefix (Join-Path $projectRoot "desktop\browser-component") 2>&1 |
            Out-File -FilePath (Join-Path $buildRoot "browser-component.log") -Encoding utf8 -ErrorAction Stop
    }
    if (-not $SkipAcceptance) {
        if (-not (Get-Command node.exe -ErrorAction SilentlyContinue)) {
            throw "node.exe not found; the required Desktop UI smoke test cannot run."
        }
        # Make the UI contract a blocking preflight, not an optional manual
        # command whose failure can be followed by an apparently good NSIS.
        Invoke-LoggedNative "Component UI smoke" {
            & node.exe (Join-Path $projectRoot "desktop\verification\components-ux-smoke.cjs") 2>&1 |
                Out-File -FilePath (Join-Path $buildRoot "components-ux-smoke.log") -Encoding utf8 -ErrorAction Stop
        }
        Invoke-LoggedNative "Skill quick source UI smoke" {
            & node.exe (Join-Path $projectRoot "desktop\verification\skill-quick-source-smoke.cjs") 2>&1 |
                Out-File -FilePath (Join-Path $buildRoot "skill-quick-source-smoke.log") -Encoding utf8 -ErrorAction Stop
        }
    }
    if (-not $SkipAcceptance) {
        foreach ($smoke in @("activity-toast-smoke.cjs", "verification-status-smoke.cjs", "wide-layout-smoke.cjs")) {
            Invoke-LoggedNative $smoke {
                & node.exe (Join-Path $projectRoot "desktop\verification\$smoke") 2>&1 |
                    Out-File -FilePath (Join-Path $buildRoot "$smoke.log") -Encoding utf8 -ErrorAction Stop
            }
        }
    }
    New-Item -ItemType Directory -Force -Path $resources | Out-Null
    if ($ModeEngineResource) {
        Invoke-LoggedNative "Verified PLA mode engine candidate resource" {
            & $Python (Join-Path $PSScriptRoot "prepare_mode_engine_resource.py") --source $ModeEngineResource --output (Join-Path $resources "mode-engine") 2>&1 |
                Out-File -FilePath (Join-Path $buildRoot "mode-engine-resource.log") -Encoding utf8 -ErrorAction Stop
        }
    }
    # Ship editable advisory defaults; user overrides live under PLA_DATA_ROOT/config.
    Copy-Item -LiteralPath (Join-Path $projectRoot "CHAGENT.md") `
        -Destination (Join-Path $resources "CHAGENT.md") -Force
    # Local releases rebuild from the exact reviewed source. CI can instead
    # supply the identical SHA-256-verified wheel without private repo access.
    if ($SkillLibrarySource -and $SkillLibraryWheel) {
        throw "Specify either -SkillLibrarySource or -SkillLibraryWheel, not both."
    }
    # Prepare the locked build environment before building the reviewed wheel.
    # The base Python may have no setuptools (e.g. Python 3.13); never use its
    # ambient generator for the deterministic source build.
    $packPython = Join-Path $buildRoot "venv\Scripts\python.exe"
    if (-not $SkipRuntime) {
        if (-not (Test-Path -LiteralPath $packPython)) {
            & $Python -m venv (Join-Path $buildRoot "venv")
            Assert-Exit "Build virtual environment"
        }
        Invoke-LoggedNative "Pinned dependencies" {
            & $packPython -m pip install -r (Join-Path $PSScriptRoot "requirements-lock.txt") 2>&1 |
                Out-File -FilePath (Join-Path $buildRoot "dependencies.log") -Encoding utf8 -ErrorAction Stop
        }
    } elseif (-not (Test-Path -LiteralPath $packPython)) {
        throw "-SkipRuntime requires the existing desktop build virtual environment; first build without -SkipRuntime."
    }
    $wheelInputArgs = if ($SkillLibraryWheel) {
        @("--wheel", $SkillLibraryWheel)
    } else {
        $skillSource = if ($SkillLibrarySource) { $SkillLibrarySource } else { Join-Path $projectRoot "workspace\skill-library" }
        @("--source", $skillSource)
    }
    Invoke-LoggedNative "Reviewed Skill Library Wheel" {
        & $packPython (Join-Path $PSScriptRoot "prepare_skill_library.py") @wheelInputArgs --resources $resources 2>&1 |
            Out-File -FilePath (Join-Path $buildRoot "skill-library-wheel.log") -Encoding utf8 -ErrorAction Stop
    }
    if (-not $SkipRuntime) {
        Invoke-LoggedNative "Frozen Runtime" {
            & $packPython -m PyInstaller --noconfirm --workpath (Join-Path $buildRoot "freeze") --distpath (Join-Path $buildRoot "frozen") (Join-Path $PSScriptRoot "runtime.spec") 2>&1 |
                Out-File -FilePath (Join-Path $buildRoot "runtime-build.log") -Encoding utf8 -ErrorAction Stop
        }
        $runtimeDir = Join-Path $resources "runtime"
        if (Test-Path -LiteralPath $runtimeDir) {
            $resolvedTarget = [IO.Path]::GetFullPath($runtimeDir)
            if (-not $resolvedTarget.StartsWith($resources + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw "Unsafe generated resource target" }
            Remove-Item -LiteralPath $resolvedTarget -Recurse -Force
        }
        Copy-Item -LiteralPath (Join-Path $buildRoot "frozen\pla-runtime") -Destination $runtimeDir -Recurse
    }
    $pythonArchive = Get-VerifiedArchive "https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip" "python-embed.zip" "009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b"
    Expand-Archive -LiteralPath $pythonArchive -DestinationPath (Join-Path $resources "python") -Force
    $tunnelArchive = Get-VerifiedArchive "https://github.com/openai/tunnel-client/releases/download/v0.0.16/tunnel-client-runtime-cloudflared-v0.0.16-windows-amd64.zip" "tunnel16.zip" "02346814ccd0a9a7a4e6d3d494e225c2befb095ede0c46cbe8d71a8d952acfcc"
    $tunnelDirectory = [IO.Path]::GetFullPath((Join-Path $resources "tunnel"))
    if (-not $tunnelDirectory.StartsWith($resources + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw "Unsafe generated Tunnel target" }
    if (Test-Path -LiteralPath $tunnelDirectory) { Remove-Item -LiteralPath $tunnelDirectory -Recurse -Force }
    Expand-Archive -LiteralPath $tunnelArchive -DestinationPath $tunnelDirectory
    Move-Item -LiteralPath (Join-Path $tunnelDirectory "tunnel-client-runtime-cloudflared.exe") -Destination (Join-Path $tunnelDirectory "tunnel-client.exe")
    $node = Join-Path $resources "node.exe"
    if (-not (Test-Path -LiteralPath $node)) { Invoke-WebRequest "https://nodejs.org/dist/v22.16.0/win-x64/node.exe" -OutFile $node }
    if ((Get-FileHash -LiteralPath $node).Hash -ne "c5ff4c736112dd483c750fd4149d30c8a116db1a49b8b3ec88be4b65e6c86c19") { throw "Node component checksum mismatch" }
    $nodeArchive = Get-VerifiedArchive "https://nodejs.org/dist/v22.16.0/node-v22.16.0-win-x64.zip" "node-22.16.0.zip" "21c2d9735c80b8f86dab19305aa6a9f6f59bbc808f68de3eef09d5832e3bfbbd"
    $nodeExpanded = Join-Path $buildRoot "node-runtime"
    Expand-Archive -LiteralPath $nodeArchive -DestinationPath $nodeExpanded -Force
    $nodeTarget = Join-Path $resources "node-runtime"
    New-Item -ItemType Directory -Force -Path $nodeTarget | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $nodeExpanded "node-v22.16.0-win-x64") | Where-Object Name -ne "node.exe" | Copy-Item -Destination $nodeTarget -Recurse -Force
    # uv is an optional official download, not a redistributed binary. This
    # keeps the base installer smaller and preserves the vendor distribution.
    $obsoleteUv = Join-Path $resources "uv.exe"
    if (Test-Path -LiteralPath $obsoleteUv) { Remove-Item -LiteralPath $obsoleteUv -Force }
    $browserDir = Join-Path $resources ".provider_envs\browser"
    New-Item -ItemType Directory -Force -Path $browserDir | Out-Null
    Copy-Item -LiteralPath (Join-Path $projectRoot "desktop\browser-component\node_modules") -Destination $browserDir -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $projectRoot "provider_manifests\browser-playwright.json") -Destination (Join-Path $resources "browser-playwright.json") -Force
    # Public reviewed assets only; developer environments and local settings are never bundled.
    # Recreate generated provider directories: copying over older builds retains
    # removed manifests (for example the retired independent DOCX provider).
    foreach ($folder in @("provider_manifests", "provider_specs", "providers")) {
        $assetTarget = Join-Path $resources "provider-assets\$folder"
        $resolvedAssets = [IO.Path]::GetFullPath($assetTarget)
        if (-not $resolvedAssets.StartsWith($resources + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw "Unsafe generated provider assets target" }
        if (Test-Path -LiteralPath $resolvedAssets) { Remove-Item -LiteralPath $resolvedAssets -Recurse -Force }
        New-Item -ItemType Directory -Force -Path $assetTarget | Out-Null
        Get-ChildItem -LiteralPath (Join-Path $projectRoot $folder) -File | Where-Object {
            $_.Extension -in @(".json", ".txt", ".py", ".mjs") -and $_.Name -notlike "*.local.*"
        } | Copy-Item -Destination $assetTarget -Force
    }
    $discoverySource = Join-Path $projectRoot "discovery_manifests"
    $discoveryTarget = Join-Path $resources "provider-assets\discovery_manifests"
    $resolvedDiscoveryTarget = [IO.Path]::GetFullPath($discoveryTarget)
    if (-not $resolvedDiscoveryTarget.StartsWith($resources + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw "Unsafe discovery manifest target" }
    if (-not (Test-Path -LiteralPath $discoverySource -PathType Container)) { throw "Discovery manifest source directory is missing." }
    if (Test-Path -LiteralPath $resolvedDiscoveryTarget) { Remove-Item -LiteralPath $resolvedDiscoveryTarget -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $discoveryTarget | Out-Null
    $discoveryFiles = @(Get-ChildItem -LiteralPath $discoverySource -Filter "*.json" -File)
    if ($discoveryFiles.Count -eq 0) { throw "No Discovery Manifests were found." }
    foreach ($manifestFile in $discoveryFiles) {
        if ($manifestFile.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "Discovery Manifest must not be a symlink: $($manifestFile.Name)" }
        Copy-Item -LiteralPath $manifestFile.FullName -Destination $discoveryTarget -Force
    }
    $publicConfig = Join-Path $resources "provider-assets\config"
    New-Item -ItemType Directory -Force -Path $publicConfig | Out-Null
    Copy-Item -LiteralPath (Join-Path $projectRoot "config\skill-library.json") -Destination $publicConfig -Force
    Copy-Item -LiteralPath (Join-Path $projectRoot "provider_patches") -Destination (Join-Path $resources "provider-assets") -Recurse -Force
    & $packPython (Join-Path $PSScriptRoot "stage_provider_policy.py") --project-root $projectRoot --resources $resources
    Assert-Exit "Provider policy import closure"
    # Remove the obsolete generated snapshot from previous local builds.
    $obsoleteSourceSnapshot = Join-Path $resources "developer-source.zip"
    if (Test-Path -LiteralPath $obsoleteSourceSnapshot) {
        Remove-Item -LiteralPath $obsoleteSourceSnapshot -Force
    }
    & $packPython (Join-Path $PSScriptRoot "licenses.py") --output (Join-Path $resources "licenses")
    Assert-Exit "License inventory"
    Get-VerifiedTextAsset "https://raw.githubusercontent.com/nodejs/node/v22.16.0/LICENSE" (Join-Path $resources "licenses\NODE-LICENSE.txt") "1ae62e2015784ba438db7b04ebd33f3c4ff3efdb824c111c4ececd99945fd52d" | Out-Null
    Get-VerifiedTextAsset "https://raw.githubusercontent.com/astral-sh/uv/0.12.24/LICENSE-MIT" (Join-Path $resources "licenses\UV-MIT-LICENSE.txt") "860e3d7a86b84e6a7012c7a635fc64df475cebc6cce34dfeb73a5982ec58176c" | Out-Null
    Get-VerifiedTextAsset "https://raw.githubusercontent.com/astral-sh/uv/0.12.24/LICENSE-APACHE" (Join-Path $resources "licenses\UV-APACHE-LICENSE.txt") "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4" | Out-Null
    Invoke-LoggedNative "Locked Rust dependencies" {
        & cargo.exe fetch --locked --manifest-path (Join-Path $projectRoot "desktop\src-tauri\Cargo.toml") 2>&1 |
            Out-File -FilePath (Join-Path $buildRoot "cargo-dependencies.log") -Encoding utf8 -ErrorAction Stop
    }
    $cargoHome = if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE ".cargo" }
    $sdkArchive = Get-VerifiedArchive "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/1.0.3800.47/microsoft.web.webview2.1.0.3800.47.nupkg" "webview2.zip" "56c9f26bdd07916a2d1949fb58a5c7e434dfa1173577dca879206050c4e718db"
    $sdkDirectory = Join-Path $buildRoot "webview2-sdk"
    Expand-Archive -LiteralPath $sdkArchive -DestinationPath $sdkDirectory -Force
    $nativeDir = Join-Path $projectRoot "desktop\src-tauri\native"
    New-Item -ItemType Directory -Force -Path $nativeDir | Out-Null
    Copy-Item -LiteralPath (Join-Path $sdkDirectory "build\native\x64\WebView2Loader.dll") -Destination (Join-Path $nativeDir "WebView2Loader.dll") -Force
    Copy-Item -LiteralPath (Join-Path $sdkDirectory "LICENSE.txt") -Destination (Join-Path $resources "licenses\MICROSOFT-WEBVIEW2-LICENSE.txt") -Force
    Copy-Item -LiteralPath (Join-Path $sdkDirectory "NOTICE.txt") -Destination (Join-Path $resources "licenses\MICROSOFT-WEBVIEW2-NOTICE.txt") -Force
    Get-VerifiedTextAsset "https://raw.githubusercontent.com/wravery/webview2-rs/edc2caf886175ccaebe86078c9cfe1ae2a187328/LICENSE" (Join-Path $resources "licenses\WEBVIEW2-RUST-MIT-LICENSE.txt") "0dcf41516e608bbcb6cdc5229feb7b86fe4a643b85e7df251133c93408fdac73" | Out-Null
    & $packPython (Join-Path $PSScriptRoot "licenses.py") --output (Join-Path $resources "licenses") --cargo-lock (Join-Path $projectRoot "desktop\src-tauri\Cargo.lock") --cargo-home $cargoHome
    Assert-Exit "Rust license inventory"
    Copy-Item -LiteralPath (Join-Path $projectRoot "LICENSE") -Destination (Join-Path $resources "licenses\PLA-APACHE-2.0-LICENSE.txt") -Force
    if (-not $SkipAcceptance) {
        Invoke-LoggedNative "Packaged MCP acceptance" {
            & $packPython (Join-Path $projectRoot "desktop\verification\packaged_mcp.py") --resources $resources --report (Join-Path $buildRoot "packaged-mcp-report.json") --browser 2>&1 |
                Out-File -FilePath (Join-Path $buildRoot "packaged-mcp.log") -Encoding utf8 -ErrorAction Stop
        }
    }
    if ($LocalModeCandidate) {
        if ($isolatedSnapshot) {
            # Tests historically depend on a developer-local host and browser
            # environment. Supply privately built equivalents rather than
            # borrowing stale/shared binaries (no registry installation).
            $privateBrowser = Join-Path $projectRoot ".provider_envs\browser"
            New-Item -ItemType Directory -Force -Path $privateBrowser | Out-Null
            Copy-Item -LiteralPath (Join-Path $projectRoot "desktop\browser-component\node_modules") -Destination $privateBrowser -Recurse
            $nativeDist = Join-Path $projectRoot "browser_extension\dist\native"
            $nativeSpec = Join-Path $buildRoot "native-host-spec"
            New-Item -ItemType Directory -Force -Path $nativeSpec | Out-Null
            $nativeBase = (& $packPython -c "import sys; print(sys.base_prefix)").Trim()
            Assert-Exit "Private Native Host Python base"
            $nativeDlls = Join-Path $nativeBase "Library\bin"
            if (Test-Path -LiteralPath $nativeDlls) { $env:PATH = "$nativeDlls;$env:PATH" }
            Invoke-LoggedNative "Private browser Native Host for isolated acceptance" {
                & $packPython -m PyInstaller --noconfirm --onedir --console --name pla-browser-host --paths (Join-Path $projectRoot "src") --exclude-module tooling --exclude-module execution --distpath $nativeDist --workpath (Join-Path $buildRoot "native-host-build") --specpath $nativeSpec (Join-Path $projectRoot "browser_extension\native\host.py") 2>&1 |
                    Out-File -FilePath (Join-Path $buildRoot "packaged-r5-native-host-build.log") -Encoding utf8 -ErrorAction Stop
            }
        }
        # Test the real generated extension, frozen runtime and an isolated
        # native host registration. Do not touch the active installed host.
        Invoke-LoggedNative "Packaged mode UI native bridge acceptance" {
            & node.exe (Join-Path $projectRoot "browser_extension\tests\runtime_restart_e2e.cjs") --ui-candidate 2>&1 |
                Out-File -FilePath (Join-Path $buildRoot "packaged-mode-ui-bridge.log") -Encoding utf8 -ErrorAction Stop
        }
        $candidateModeMetadata = Get-Content -LiteralPath (Join-Path $resources "mode-engine\PLA_COS_BACKEND_STAGE.json") -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($candidateModeMetadata.ui_revision -eq "pla-ui-3") {
            Invoke-LoggedNative "Packaged dual-source tool activity acceptance" {
                & node.exe (Join-Path $projectRoot "browser_extension\cos_mode\test_tool_activity.cjs") (Join-Path $resources "mode-engine") 2>&1 |
                    Out-File -FilePath (Join-Path $buildRoot "packaged-tool-activity.log") -Encoding utf8 -ErrorAction Stop
            }
        } elseif ($candidateModeMetadata.ui_revision -eq "pla-ui-4") {
            Invoke-LoggedNative "Packaged automatic per-page tool status acceptance" {
                & node.exe (Join-Path $projectRoot "browser_extension\cos_mode\test_tool_status.cjs") (Join-Path $resources "mode-engine") 2>&1 |
                    Out-File -FilePath (Join-Path $buildRoot "packaged-tool-status.log") -Encoding utf8 -ErrorAction Stop
            }
        } elseif ($candidateModeMetadata.ui_revision -eq "pla-ui-5") {
            if ($candidateModeMetadata.r5_page_isolation -eq 1) {
                $fixtureRunner = Join-Path $projectRoot "browser_extension\cos_mode\test_page_isolation_regressions_r5.py"
                $candidateSiblings = Split-Path $ModeEngineResource -Parent
                Invoke-LoggedNative "Packaged R5 namespaced receipt and status acceptance" {
                    & $packPython $fixtureRunner --candidate (Join-Path $resources "mode-engine") --fixture test_tool_receipt_display_r5.cjs 2>&1 |
                        Out-File -FilePath (Join-Path $buildRoot "packaged-r5-status.log") -Encoding utf8 -ErrorAction Stop
                }
                Invoke-LoggedNative "Packaged R5 namespaced receipt clock acceptance" {
                    & $packPython $fixtureRunner --candidate (Join-Path $resources "mode-engine") --fixture test_tool_receipt_clock_r5.cjs 2>&1 |
                        Out-File -FilePath (Join-Path $buildRoot "packaged-r5-receipt-clock.log") -Encoding utf8 -ErrorAction Stop
                }
                Invoke-LoggedNative "Packaged R5 namespaced ownership browser acceptance" {
                    & $packPython $fixtureRunner --candidate (Join-Path $resources "mode-engine") --fixture test_display_ownership_delivery_r5.cjs 2>&1 |
                        Out-File -FilePath (Join-Path $buildRoot "packaged-r5-display-ownership.log") -Encoding utf8 -ErrorAction Stop
                }
                Invoke-LoggedNative "Packaged R5 page isolation co-resident observer and send acceptance" {
                    & node.exe (Join-Path $projectRoot "browser_extension\cos_mode\test_page_isolation_r5.cjs") (Join-Path $resources "mode-engine") (Join-Path $candidateSiblings "cos-upstream-v2.1.56-delta") (Join-Path $candidateSiblings "cos-mode-r5-display-ownership-v4") 2>&1 |
                        Out-File -FilePath (Join-Path $buildRoot "packaged-r5-page-isolation.log") -Encoding utf8 -ErrorAction Stop
                }
                if ($candidateModeMetadata.r5_observer_lifecycle -eq 1) {
                    if ($candidateModeMetadata.r5_goal_receipt_isolation -eq 1) {
                        Invoke-LoggedNative "Packaged R5 receipt isolation and observer lifecycle acceptance" {
                            & $packPython (Join-Path $projectRoot "browser_extension\cos_mode\stage_goal_receipt_isolation_r5.py") --verify-resource (Join-Path $resources "mode-engine") --lineage-root $candidateSiblings 2>&1 |
                                Out-File -FilePath (Join-Path $buildRoot "packaged-r5-receipt-isolation.log") -Encoding utf8 -ErrorAction Stop
                        }
                    } else {
                        Invoke-LoggedNative "Packaged R5 observer lifecycle and retry guard acceptance" {
                            & $packPython (Join-Path $projectRoot "browser_extension\cos_mode\stage_goal_observer_delivery_r5.py") --verify-resource (Join-Path $resources "mode-engine") --lineage-root $candidateSiblings 2>&1 |
                                Out-File -FilePath (Join-Path $buildRoot "packaged-r5-observer-lifecycle.log") -Encoding utf8 -ErrorAction Stop
                        }
                    }
                    Invoke-LoggedNative "Packaged R5 durable Goal retry sidecar acceptance" {
                        $priorPythonPath = $env:PYTHONPATH
                        try {
                            $env:PYTHONPATH = Join-Path $projectRoot "src"
                            & $packPython (Join-Path $projectRoot "browser_extension\cos_mode\test_goal_retry_guard_sidecar_r5.py") --candidate (Join-Path $resources "mode-engine") 2>&1 |
                                Out-File -FilePath (Join-Path $buildRoot "packaged-r5-goal-retry-guard.log") -Encoding utf8 -ErrorAction Stop
                        } finally {
                            $env:PYTHONPATH = $priorPythonPath
                        }
                    }
                }
            } elseif ($candidateModeMetadata.r5_display_ownership_delivery -eq 2) {
                Invoke-LoggedNative "Packaged R5 display delivery receipt and status acceptance" {
                    & node.exe (Join-Path $projectRoot "browser_extension\cos_mode\test_tool_receipt_display_r5.cjs") (Join-Path $resources "mode-engine") 2>&1 |
                        Out-File -FilePath (Join-Path $buildRoot "packaged-r5-status.log") -Encoding utf8 -ErrorAction Stop
                }
                Invoke-LoggedNative "Packaged R5 receipt clock acceptance" {
                    & node.exe (Join-Path $projectRoot "browser_extension\cos_mode\test_tool_receipt_clock_r5.cjs") (Join-Path $resources "mode-engine") 2>&1 |
                        Out-File -FilePath (Join-Path $buildRoot "packaged-r5-receipt-clock.log") -Encoding utf8 -ErrorAction Stop
                }
                Invoke-LoggedNative "Packaged R5 display ownership browser acceptance" {
                    & node.exe (Join-Path $projectRoot "browser_extension\cos_mode\test_display_ownership_delivery_r5.cjs") (Join-Path $resources "mode-engine") 2>&1 |
                        Out-File -FilePath (Join-Path $buildRoot "packaged-r5-display-ownership.log") -Encoding utf8 -ErrorAction Stop
                }
            } else {
                Invoke-LoggedNative "Packaged R5 unified status acceptance" {
                    & node.exe (Join-Path $projectRoot "browser_extension\cos_mode\test_mode_status_r5.cjs") (Join-Path $resources "mode-engine") 2>&1 |
                        Out-File -FilePath (Join-Path $buildRoot "packaged-r5-status.log") -Encoding utf8 -ErrorAction Stop
                }
            }
            Invoke-LoggedNative "Packaged R5 settings and Plan acceptance" {
                & $packPython (Join-Path $projectRoot "browser_extension\cos_mode\test_mode_delivery_r5.py") --candidate (Join-Path $resources "mode-engine") 2>&1 |
                    Out-File -FilePath (Join-Path $buildRoot "packaged-r5-delivery.log") -Encoding utf8 -ErrorAction Stop
            }
            Invoke-LoggedNative "Packaged R5 helper and Finish compatibility acceptance" {
                & $packPython (Join-Path $projectRoot "browser_extension\cos_mode\test_mode_finish_r5.py") --candidate (Join-Path $resources "mode-engine") 2>&1 |
                    Out-File -FilePath (Join-Path $buildRoot "packaged-r5-finish.log") -Encoding utf8 -ErrorAction Stop
            }
            Invoke-LoggedNative "Packaged R5 native Finish receipt projection acceptance" {
                & node.exe (Join-Path $projectRoot "browser_extension\cos_mode\test_mode_finish_r5_receipt.cjs") (Join-Path $resources "mode-engine") 2>&1 |
                    Out-File -FilePath (Join-Path $buildRoot "packaged-r5-finish-receipt.log") -Encoding utf8 -ErrorAction Stop
            }
            Invoke-LoggedNative "Packaged R5 explicit Goal and Loop helper acceptance" {
                & $packPython (Join-Path $projectRoot "browser_extension\cos_mode\test_mode_delivery_r5_helpers.py") --candidate (Join-Path $resources "mode-engine") 2>&1 |
                    Out-File -FilePath (Join-Path $buildRoot "packaged-r5-helpers.log") -Encoding utf8 -ErrorAction Stop
            }
            Invoke-LoggedNative "Packaged R5 late Finish receipt gate acceptance" {
                & $packPython (Join-Path $projectRoot "browser_extension\cos_mode\test_mode_finish_r5.py") --candidate (Join-Path $resources "mode-engine") --receipt-gate-only 2>&1 |
                    Out-File -FilePath (Join-Path $buildRoot "packaged-r5-finish-gate.log") -Encoding utf8 -ErrorAction Stop
            }
            if ($candidateModeMetadata.r5_tool_receipt_repair -eq 2) {
                Invoke-LoggedNative "Packaged R5 receipt repair acceptance" {
                    & node.exe (Join-Path $projectRoot "browser_extension\cos_mode\test_tool_receipt_repair_r5.cjs") (Join-Path $resources "mode-engine") 2>&1 |
                        Out-File -FilePath (Join-Path $buildRoot "packaged-r5-receipt-repair.log") -Encoding utf8 -ErrorAction Stop
                }
            }
            if ($candidateModeMetadata.r5_human_pause -eq 2) {
                Invoke-LoggedNative "Packaged R5 human intervention pause acceptance" {
                    $priorPythonPath = $env:PYTHONPATH
                    try {
                        $env:PYTHONPATH = Join-Path $projectRoot "src"
                        & $packPython (Join-Path $projectRoot "browser_extension\cos_mode\test_goal_human_pause_r5.py") --candidate (Join-Path $resources "mode-engine") 2>&1 |
                            Out-File -FilePath (Join-Path $buildRoot "packaged-r5-human-pause.log") -Encoding utf8 -ErrorAction Stop
                    } finally {
                        $env:PYTHONPATH = $priorPythonPath
                    }
                }
            } elseif ($candidateModeMetadata.r5_human_pause) {
                throw "R5 human-pause delivery requires the reviewed version 2 packaging gate."
            }
        }
    }
    Set-Location -LiteralPath (Join-Path $projectRoot "desktop")
    Invoke-LoggedNative "Frontend dependencies" {
        & npm.cmd ci 2>&1 |
            Out-File -FilePath (Join-Path $buildRoot "frontend-dependencies.log") -Encoding utf8 -ErrorAction Stop
    }
    $tauriArgs = @("run", "build", "--")
    if ($useSignedUpdater) {
        # The Tauri CLI reads plugins.updater.pubkey from its merged build
        # config when signing. The Rust compile-time key alone is not enough.
        # Keep the tracked template key-free and generate an ignored local
        # config containing only the *public* key.
        $updaterTemplatePath = Join-Path $projectRoot "desktop\src-tauri\tauri.updater.conf.json"
        $updaterConfig = Get-Content -LiteralPath $updaterTemplatePath -Raw | ConvertFrom-Json
        if ($updaterConfig.bundle.createUpdaterArtifacts -ne $true -or
            -not $updaterConfig.plugins.updater) {
            throw "Invalid Tauri updater configuration template."
        }
        $updaterConfig.plugins.updater.pubkey = $pubkey
        $generatedUpdaterConfig = Join-Path $buildRoot "tauri.updater.generated.conf.json"
        $updaterJson = $updaterConfig | ConvertTo-Json -Depth 20
        [IO.File]::WriteAllText($generatedUpdaterConfig, $updaterJson)
        $tauriArgs += @("--config", $generatedUpdaterConfig)
    }
    $tauriArgs += @("--", "--locked")
    # Tauri's generated Windows resource archive can retain an older ICO
    # after icon-only changes. Rebuild this package's native resources from the
    # current tauri.conf.json and icons before producing the installer.
    Invoke-LoggedNative "Clean PLA Desktop native bundle resources" {
        & cargo.exe clean --package pla-desktop --manifest-path (Join-Path $projectRoot "desktop\\src-tauri\\Cargo.toml") 2>&1 |
            Out-File -FilePath (Join-Path $buildRoot "icon-resource-clean.log") -Encoding utf8 -ErrorAction Stop
    }
    # Bound concurrent rustc processes to reduce memory/commit pressure on
    # 16 GiB Windows machines. -CargoJobs 1 is available for tight systems.
    $env:CARGO_BUILD_JOBS = [string]$CargoJobs
    if ($ModeEngineResource -and $selectedModeMetadata.ui_revision -eq "pla-ui-5") {
        $stagedMode = Join-Path $resources "mode-engine"
        foreach ($pairPath in @($selectedManifestPath, (Join-Path $stagedMode "PLA_COS_BACKEND_STAGE.json"))) {
            if ((Get-FileHash -LiteralPath $pairPath -Algorithm SHA256).Hash -ne $selectedModeHash) {
                throw "R5 selected or staged pair changed during build."
            }
        }
        Invoke-LoggedNative "Final R5 paired resource verification" {
            & $packPython (Join-Path $projectRoot "browser_extension\cos_mode\verify_mode_ui_delivery.py") --resource $stagedMode --expected $ModeEngineResource --check-shared-source 2>&1 |
                Out-File -FilePath (Join-Path $buildRoot "packaged-r5-final-pair.log") -Encoding utf8 -ErrorAction Stop
        }
    }
    Invoke-LoggedNative "Tauri NSIS installer" {
        & npm.cmd @tauriArgs 2>&1 |
            Out-File -FilePath (Join-Path $buildRoot "installer-build.log") -Encoding utf8 -ErrorAction Stop
    }
    if ($useSignedUpdater) {
        # A successful NSIS build is not sufficient if Tauri failed to embed
        # the bundle-type marker required to select the correct updater.
        $installerBuildLog = Get-Content -LiteralPath (Join-Path $buildRoot "installer-build.log") -Raw
        if ($installerBuildLog -match '__TAURI_BUNDLE_TYPE variable not found in binary') {
            throw "Tauri bundle-type marker is missing; signed updater build cannot be trusted. See installer-build.log."
        }
    }
    $releaseRoot = Join-Path $projectRoot $(if ($LocalTestOnly) { "dist\desktop-local-$LocalCandidateLabel" } elseif ($LocalModeCandidate -and $candidateModeMetadata.ui_revision -eq "pla-ui-5") { "dist\desktop-local-mode-candidate-ui-r5" } elseif ($LocalModeCandidate -and $candidateModeMetadata.ui_revision -eq "pla-ui-4") { "dist\desktop-local-mode-candidate-ui-r4" } elseif ($LocalModeCandidate -and $candidateModeMetadata.ui_revision -eq "pla-ui-3") { "dist\desktop-local-mode-candidate-ui-r3" } elseif ($LocalModeCandidate) { "dist\desktop-local-mode-candidate" } elseif ($LocalSignedTest) { "dist\desktop-local-signed-test" } else { "dist\desktop-v1" })
    if ($LocalCandidateLabel) {
        $releaseRoot = $labelledReleaseRoot
        if (Test-Path -LiteralPath $releaseRoot) { throw "The labelled candidate output appeared during build; refusing to overwrite." }
    }
    New-Item -ItemType Directory -Force -Path $releaseRoot | Out-Null
    $releaseVersion = (Get-Content -LiteralPath (Join-Path $projectRoot "desktop\src-tauri\tauri.conf.json") -Raw | ConvertFrom-Json).version
    $cargoTargetRoot = if ($env:CARGO_TARGET_DIR) { [IO.Path]::GetFullPath($env:CARGO_TARGET_DIR) } else { Join-Path $projectRoot "desktop\src-tauri\target" }
    if ($LocalCandidateLabel -and -not $cargoTargetRoot.StartsWith($buildRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Labelled candidate Cargo output escaped its isolated build root."
    }
    $nsisBundleDirectory = Join-Path $cargoTargetRoot "release\bundle\nsis"
    $installers = @(Get-ChildItem -LiteralPath $nsisBundleDirectory -Filter "PLA Desktop_${releaseVersion}_x64-setup.exe")
    if ($installers.Count -ne 1) { throw "Expected one NSIS installer" }
    # In Tauri v2 createUpdaterArtifacts=true, the NSIS .exe is itself the
    # signed update artifact; v1Compatible alone creates .nsis.zip archives.
    $assetName = "PLA.Desktop_${releaseVersion}_x64-setup.exe"
    $installer = Join-Path $releaseRoot $assetName
    Copy-Item -LiteralPath $installers[0].FullName -Destination $installer -Force
    $digest = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
    [IO.File]::WriteAllText((Join-Path $releaseRoot "SHA256SUMS.txt"), "$digest  $assetName`n")
    if ($useSignedUpdater) {
        $sourceSignature = "$($installers[0].FullName).sig"
        if (-not (Test-Path -LiteralPath $sourceSignature -PathType Leaf)) {
            throw "Tauri did not produce the signed NSIS installer .exe.sig; signed release blocked."
        }
        $assetSignature = Join-Path $releaseRoot "$assetName.sig"
        Copy-Item -LiteralPath $sourceSignature -Destination $assetSignature -Force
        & $Python (Join-Path $projectRoot "scripts/build_signed_updater_manifest.py") --version $releaseVersion --installer $installer --signature $assetSignature --output (Join-Path $releaseRoot "latest.json")
        Assert-Exit "Signed updater manifest"
    } else {
        # Do not accidentally publish signed artifacts from an earlier build.
        foreach ($obsolete in @("latest.json", "$assetName.sig", "PLA.Desktop_${releaseVersion}_x64-setup.nsis.zip", "PLA.Desktop_${releaseVersion}_x64-setup.nsis.zip.sig")) {
            $obsoletePath = Join-Path $releaseRoot $obsolete
            if (Test-Path -LiteralPath $obsoletePath) { Remove-Item -LiteralPath $obsoletePath -Force }
        }
    }
    if ($isolatedSnapshot) {
        $revision = $isolatedSnapshot.source_commit
        $trackedContentDirty = $true
        $untrackedSource = @()
        Copy-Item -LiteralPath $snapshotMarker -Destination (Join-Path $releaseRoot "source-snapshot.json")
        Copy-Item -LiteralPath (Join-Path $buildRoot "packaged-r5-native-host-build.log") -Destination $releaseRoot
    } else {
    $revision = & git rev-parse HEAD
    # Git status can retain a stat-only change after Tauri rewrites CRLF/LF.
    # Compare actual tracked content (staged and unstaged) and non-ignored new files.
    & git diff --quiet HEAD --
    if ($LASTEXITCODE -notin 0,1) { throw "Unable to verify build source content" }
    $trackedContentDirty = $LASTEXITCODE -eq 1
    $untrackedSource = @(& git -C $projectRoot ls-files --others --exclude-standard)
    Assert-Exit "Untracked source inventory"
    }
    $resourceTreeSha256 = if ($LocalTestOnly) { Get-DirectorySha256 $resources } else { $null }
    [ordered]@{ version = $releaseVersion; source_commit = $revision; source_dirty = ($trackedContentDirty -or $untrackedSource.Count -gt 0); release_channel = $(if ($LocalTestOnly -or $LocalModeCandidate -or $LocalSignedTest) { "local-test-only" } else { "stable-candidate" }); publishable = (-not $LocalTestOnly -and -not $LocalModeCandidate -and -not $LocalSignedTest -and -not ($trackedContentDirty -or $untrackedSource.Count -gt 0)); installer = $assetName; sha256 = $digest; resources_sha256 = $resourceTreeSha256; updater_signature = [bool]$useSignedUpdater; windows_authenticode_signed = $false; updates = $(if ($useSignedUpdater) { "signed_tauri_updater" } else { "disabled" }); preserved_mode_engine_manifest_sha256 = $preservedModeEngineManifestSha256; preserved_mode_engine_tree_sha256 = $preservedModeEngineTreeSha256; preserved_mode_engine_ui_revision = $preservedModeEngineUiRevision } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $releaseRoot "build-manifest.json") -Encoding utf8
    if ($LocalTestOnly) {
        $modeEngineAfterBuild = Get-DirectorySha256 (Join-Path $resources "mode-engine")
        if ($modeEngineAfterBuild -ne $preservedModeEngineTreeSha256) {
            throw "Existing mode-engine resource changed during the local-test-only build; candidate delivery blocked."
        }
        [IO.File]::WriteAllText((Join-Path $releaseRoot "DO_NOT_PUBLISH.txt"), "Local-test-only PLA Shell integration candidate built from the current worktree. Do not upload or publish these artifacts.`n")
        Copy-Item -LiteralPath (Join-Path $buildRoot "packaged-mcp-report.json") -Destination $releaseRoot -Force
        $resourceManifest = New-ResourceManifest $resources (Join-Path $releaseRoot "resource-manifest.json")
        if ($resourceManifest.tree_sha256 -ne $resourceTreeSha256 -or $resourceManifest.file_count -lt 1 -or $resourceManifest.total_bytes -lt 1) {
            throw "Staged resource manifest failed its tree/count/size consistency check."
        }
        $logsRoot = Join-Path $releaseRoot "logs"
        New-Item -ItemType Directory -Force -Path $logsRoot | Out-Null
        $copiedLogs = @()
        foreach ($log in @(Get-ChildItem -LiteralPath $buildRoot -Recurse -File -Filter "*.log" | Where-Object { $_.LastWriteTime -ge $buildStartedAt } | Sort-Object FullName)) {
            $destination = Join-Path $logsRoot $log.Name
            if (Test-Path -LiteralPath $destination) { $destination = Join-Path $logsRoot ($log.BaseName + "-" + [guid]::NewGuid().ToString("N").Substring(0,8) + $log.Extension) }
            Copy-Item -LiteralPath $log.FullName -Destination $destination -Force
            $copiedLogs += [ordered]@{ name = (Split-Path -Leaf $destination); source = $log.FullName; size_bytes = [long]$log.Length; sha256 = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash.ToLowerInvariant() }
        }
        [ordered]@{ label = $LocalCandidateLabel; version = $releaseVersion; source_commit = $revision; source_dirty = ($trackedContentDirty -or $untrackedSource.Count -gt 0); release_channel = "local-test-only"; publishable = $false; packaged_mcp_acceptance = "passed"; desktop_manager_approval_rpc = "passed"; desktop_human_approval_ui = "not_tested"; tunnel_e2e = "not_tested"; live_chatgpt_page_acceptance = "pending"; installer_sha256 = $digest; installer_size_bytes = [long](Get-Item -LiteralPath $installer).Length; resources_sha256 = $resourceManifest.tree_sha256; resource_file_count = $resourceManifest.file_count; resources_total_bytes = $resourceManifest.total_bytes; build_log_count = $copiedLogs.Count; preserved_mode_engine_manifest_sha256 = $preservedModeEngineManifestSha256; preserved_mode_engine_tree_sha256 = $preservedModeEngineTreeSha256; preserved_mode_engine_ui_revision = $preservedModeEngineUiRevision } | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath (Join-Path $releaseRoot "local-test-only-manifest.json") -Encoding utf8
        $copiedLogs | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $logsRoot "index.json") -Encoding utf8
        Copy-Item -LiteralPath (Join-Path $projectRoot "docs\pla_unified_shell_execution_20261206.md") -Destination $releaseRoot -Force
        Copy-Item -LiteralPath (Join-Path $projectRoot "docs\pla_host_interactive_shell_20261206.md") -Destination $releaseRoot -Force
    }
    if ($LocalSignedTest) {
        [IO.File]::WriteAllText((Join-Path $releaseRoot "DO_NOT_PUBLISH.txt"), "Local signed test build from an unreviewed worktree. Do not upload or publish these artifacts.`n")
    }
    if ($LocalModeCandidate) {
        [IO.File]::WriteAllText((Join-Path $releaseRoot "DO_NOT_PUBLISH.txt"), "Local unsigned mode/UI candidate for manual installation and real ChatGPT acceptance. Do not publish.`n")
        $modeMetadataPath = Join-Path $resources "mode-engine\PLA_COS_BACKEND_STAGE.json"
        $modeMetadata = Get-Content -LiteralPath $modeMetadataPath -Raw -Encoding UTF8 | ConvertFrom-Json
        [ordered]@{ ui_revision = $modeMetadata.ui_revision; upstream_commit = $modeMetadata.upstream_commit; verified_resource_sha256 = (Get-FileHash -LiteralPath $modeMetadataPath -Algorithm SHA256).Hash.ToLowerInvariant(); r5_pair_protocol = $modeMetadata.r5_pair_protocol; r5_finish_state_version = $modeMetadata.r5_finish_state_version; r5_finish_receipt_gate = $modeMetadata.r5_finish_receipt_gate; r5_human_pause = $modeMetadata.r5_human_pause; r5_tool_receipt_display = $modeMetadata.r5_tool_receipt_display; r5_tool_receipt_repair = $modeMetadata.r5_tool_receipt_repair; r5_goal_retry_guard = $modeMetadata.r5_goal_retry_guard; r5_observer_lifecycle = $modeMetadata.r5_observer_lifecycle; r5_goal_receipt_isolation = $modeMetadata.r5_goal_receipt_isolation; live_chatgpt_acceptance = "pending" } | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $releaseRoot "mode-ui-manifest.json") -Encoding utf8
        Copy-Item -LiteralPath (Join-Path $buildRoot "packaged-mcp-report.json") -Destination $releaseRoot -Force
        Copy-Item -LiteralPath (Join-Path $buildRoot "packaged-mode-ui-bridge.log") -Destination $releaseRoot -Force
        if ($modeMetadata.ui_revision -eq "pla-ui-3") {
            Copy-Item -LiteralPath (Join-Path $buildRoot "packaged-tool-activity.log") -Destination $releaseRoot -Force
        } elseif ($modeMetadata.ui_revision -eq "pla-ui-4") {
            Copy-Item -LiteralPath (Join-Path $buildRoot "packaged-tool-status.log") -Destination $releaseRoot -Force
        } elseif ($modeMetadata.ui_revision -eq "pla-ui-5") {
            foreach ($name in @("packaged-r5-status.log", "packaged-r5-delivery.log", "packaged-r5-finish.log", "packaged-r5-finish-receipt.log", "packaged-r5-helpers.log", "packaged-r5-finish-gate.log", "packaged-r5-final-pair.log")) {
                Copy-Item -LiteralPath (Join-Path $buildRoot $name) -Destination $releaseRoot -Force
            }
            if ($modeMetadata.r5_tool_receipt_repair -eq 2) {
                Copy-Item -LiteralPath (Join-Path $buildRoot "packaged-r5-receipt-repair.log") -Destination $releaseRoot -Force
            }
            if ($modeMetadata.r5_human_pause -eq 2) {
                Copy-Item -LiteralPath (Join-Path $buildRoot "packaged-r5-human-pause.log") -Destination $releaseRoot -Force
            }
            if ($modeMetadata.r5_page_isolation -eq 1) {
                foreach ($name in @("packaged-r5-page-isolation.log", "packaged-r5-receipt-clock.log", "packaged-r5-display-ownership.log")) {
                    Copy-Item -LiteralPath (Join-Path $buildRoot $name) -Destination $releaseRoot -Force
                }
            }
            if ($modeMetadata.r5_observer_lifecycle -eq 1) {
                $observerLog = if ($modeMetadata.r5_goal_receipt_isolation -eq 1) { "packaged-r5-receipt-isolation.log" } else { "packaged-r5-observer-lifecycle.log" }
                foreach ($name in @($observerLog, "packaged-r5-goal-retry-guard.log")) {
                    Copy-Item -LiteralPath (Join-Path $buildRoot $name) -Destination $releaseRoot -Force
                }
            }
            if ($isolatedSnapshot -and $isolatedSnapshot.r5_windows_identity) {
                Copy-Item -LiteralPath (Join-Path $buildRoot "r5-windows-identity.log") -Destination $releaseRoot -Force
            }
        }
    }
    # Refresh the delivery's notices from this exact build, not an earlier candidate.
    $noticeTarget = Join-Path $releaseRoot "third-party-licenses\runtime"
    New-Item -ItemType Directory -Force -Path $noticeTarget | Out-Null
    Get-ChildItem -LiteralPath (Join-Path $resources "licenses") | Copy-Item -Destination $noticeTarget -Recurse -Force
    Copy-Item -LiteralPath (Join-Path $resources "python\LICENSE.txt") -Destination (Join-Path $releaseRoot "third-party-licenses\PYTHON-EXECUTION-LICENSE.txt") -Force
    $tunnelNotices = Join-Path $releaseRoot "third-party-licenses\tunnel"
    New-Item -ItemType Directory -Force -Path $tunnelNotices | Out-Null
    Get-ChildItem -LiteralPath $tunnelDirectory -File | Where-Object { $_.Extension -ne ".exe" } | Copy-Item -Destination $tunnelNotices -Force
    Get-ChildItem -LiteralPath (Join-Path $projectRoot "docs") -File | Where-Object { $_.Name -like "desktop-v1*.md" } | Copy-Item -Destination $releaseRoot -Force
    Copy-Item -LiteralPath (Join-Path $projectRoot "docs\desktop-v1-third-party-notices.md") -Destination (Join-Path $releaseRoot "THIRD-PARTY-NOTICES.md") -Force
    Copy-Item -LiteralPath (Join-Path $projectRoot "LICENSE") -Destination (Join-Path $releaseRoot "LICENSE") -Force
    if ($LocalTestOnly) {
        # Generate the delivery checksum only after every common release asset
        # and third-party notice has been copied into the candidate directory.
        $deliveryLines = foreach ($file in @(Get-ChildItem -LiteralPath $releaseRoot -Recurse -File | Where-Object { $_.Name -ne "DELIVERY_SHA256SUMS.txt" } | Sort-Object FullName)) {
            $relative = $file.FullName.Substring($releaseRoot.Length).TrimStart([char[]]@([char]92, [char]47)).Replace([string][char]92, '/')
            "{0}  {1}" -f (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant(), $relative
        }
        $deliveryLines | Set-Content -LiteralPath (Join-Path $releaseRoot "DELIVERY_SHA256SUMS.txt") -Encoding utf8
    }
    Write-Output "Installer: $installer"
    Write-Output "SHA-256: $digest"
} finally {
    $env:PATH = $originalPath
    if ($null -eq $originalCargoTargetDir) { Remove-Item Env:CARGO_TARGET_DIR -ErrorAction SilentlyContinue } else { $env:CARGO_TARGET_DIR = $originalCargoTargetDir }
    if ($null -eq $originalE2EPython) { Remove-Item Env:PLA_E2E_PYTHON -ErrorAction SilentlyContinue } else { $env:PLA_E2E_PYTHON = $originalE2EPython }
    if ($null -eq $originalCargoBuildJobs) {
        Remove-Item Env:CARGO_BUILD_JOBS -ErrorAction SilentlyContinue
    } else {
        $env:CARGO_BUILD_JOBS = $originalCargoBuildJobs
    }
    if ($null -eq $originalUpdaterKey) {
        Remove-Item Env:PLA_UPDATER_PUBLIC_KEY -ErrorAction SilentlyContinue
    } else {
        $env:PLA_UPDATER_PUBLIC_KEY = $originalUpdaterKey
    }
    Set-Location -LiteralPath $originalDirectory
}
