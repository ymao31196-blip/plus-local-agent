param(
    [Parameter(Mandatory=$true)][string]$RuntimeExe,
    [string]$DataRoot = (Join-Path $env:LOCALAPPDATA "io.pla.desktop"),
    [int]$Port = 0,
    [string]$Device = "PLA Desktop",
    [string]$InstallRoot = (Join-Path $env:LOCALAPPDATA "PLA Browser Companion"),
    [switch]$SkipRegistry
)

$ErrorActionPreference = "Stop"
$hostName = "io.pla.browser_companion"
$origin = "chrome-extension://idkmjhpfmbbhkopfhijahbigpdbfacea/"
$runtime = (Resolve-Path -LiteralPath $RuntimeExe).Path
$data = (Resolve-Path -LiteralPath $DataRoot).Path
if (-not (Test-Path -LiteralPath $runtime -PathType Leaf)) { throw "Runtime executable required" }
if (-not (Test-Path -LiteralPath (Join-Path $data "state") -PathType Container)) { throw "PLA state directory missing" }
if ($Port -eq 0) {
    $config = Get-Content -LiteralPath (Join-Path $data "config\desktop.json") -Raw | ConvertFrom-Json
    $Port = [int]$config.runtime_port
}
if ($Port -lt 1024 -or $Port -gt 65535 -or $Device.Length -lt 1 -or $Device.Length -gt 64) { throw "Invalid port or device label" }

$build = Join-Path $PSScriptRoot "dist\native\pla-browser-host"
if (-not (Test-Path -LiteralPath (Join-Path $build "pla-browser-host.exe") -PathType Leaf)) { throw "Run build.ps1 first" }
$install = [IO.Path]::GetFullPath($InstallRoot)
New-Item -ItemType Directory -Force -Path $install | Out-Null
$manifestPath = Join-Path $install "native-host.json"
$hostDir = Join-Path $install "host"
$hostExe = Join-Path $hostDir "pla-browser-host.exe"

$busyHost = Get-Process pla-browser-host -ErrorAction SilentlyContinue | Where-Object {
    $_.Path -and $_.Path.Equals($hostExe, [StringComparison]::OrdinalIgnoreCase)
}
if ($busyHost) { throw "PLA Browser Companion host is in use. Close the panel and wait for idle release, or disable the extension, before updating." }

$keys = @("HKCU:\Software\Google\Chrome\NativeMessagingHosts\$hostName", "HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\$hostName")
$registryBefore = @{}
if (-not $SkipRegistry) {
    foreach ($key in $keys) {
        $exists = Test-Path -LiteralPath $key
        $value = if ($exists) { (Get-Item -LiteralPath $key).GetValue("") } else { $null }
        $registryBefore[$key] = @{ exists = $exists; value = $value }
        if ($exists -and $value -ne $manifestPath) { throw "Conflicting native host registration: $key" }
    }
}

$deviceId = [guid]::NewGuid().ToString("N")
$oldHostConfig = Join-Path $hostDir "host-config.json"
if (Test-Path -LiteralPath $oldHostConfig -PathType Leaf) {
    $old = Get-Content -LiteralPath $oldHostConfig -Raw | ConvertFrom-Json
    if ($old.device_id -is [string] -and $old.device_id -match "^[0-9a-f]{32}$") { $deviceId = $old.device_id }
}

# A packaged delivery carries an exact file manifest. Verify the staged
# PyInstaller tree before replacing the currently registered native host.
$packageManifestPath = Join-Path $PSScriptRoot "BROWSER-COMPANION-MANIFEST.json"
if (Test-Path -LiteralPath $packageManifestPath -PathType Leaf) {
    $packageManifest = Get-Content -LiteralPath $packageManifestPath -Raw | ConvertFrom-Json
    $prefix = "dist/native/pla-browser-host/"
    $hostEntries = @($packageManifest.files | Where-Object { $_.path.StartsWith($prefix, [StringComparison]::Ordinal) })
    if ($hostEntries.Count -lt 1) { throw "Browser Companion manifest has no native-host files" }
    foreach ($entry in $hostEntries) {
        $relative = ([string]$entry.path).Substring($prefix.Length).Replace('/', [string][char]92)
        $source = Join-Path $build $relative
        if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw "Native-host package file is missing: $($entry.path)" }
        $actualSize = (Get-Item -LiteralPath $source).Length
        $actualHash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actualSize -ne $entry.size_bytes -or $actualHash -ne $entry.sha256) { throw "Native-host package integrity mismatch: $($entry.path)" }
    }
    $actualHostFiles = @(Get-ChildItem -LiteralPath $build -Recurse -File)
    if ($actualHostFiles.Count -ne $hostEntries.Count) { throw "Native-host package file count differs from its manifest" }
}

$stageDir = Join-Path $install (".host-stage-" + [guid]::NewGuid().ToString("N"))
$backupDir = Join-Path $install (".host-backup-" + [guid]::NewGuid().ToString("N"))
$manifestTemp = Join-Path $install (".native-host-" + [guid]::NewGuid().ToString("N") + ".json")
if ((Test-Path -LiteralPath $hostDir) -and -not (Get-Item -LiteralPath $hostDir).PSIsContainer) { throw "Native host install path exists but is not a directory" }
$oldHostExists = Test-Path -LiteralPath $hostDir -PathType Container
$oldManifestExists = Test-Path -LiteralPath $manifestPath -PathType Leaf
$oldManifestBytes = if ($oldManifestExists) { [IO.File]::ReadAllBytes($manifestPath) } else { $null }
$oldHostMoved = $false
$committed = $false
$utf8 = New-Object System.Text.UTF8Encoding($false)

try {
    New-Item -ItemType Directory -Path $stageDir | Out-Null
    Copy-Item -Path (Join-Path $build "*") -Destination $stageDir -Recurse -Force
    if (-not (Test-Path -LiteralPath (Join-Path $stageDir "pla-browser-host.exe") -PathType Leaf)) { throw "Staged native host executable is missing" }

    $stagedConfig = Join-Path $stageDir "host-config.json"
    [IO.File]::WriteAllText($stagedConfig, (@{data_root=$data;runtime_exe=$runtime;port=$Port;device=$Device;device_id=$deviceId} | ConvertTo-Json -Depth 4), $utf8)
    [IO.File]::WriteAllText($manifestTemp, (@{name=$hostName;description="PLA read-only runtime companion";path=$hostExe;type="stdio";allowed_origins=@($origin)} | ConvertTo-Json -Depth 4), $utf8)

    # Same-volume directory moves prevent stale files from an older PyInstaller
    # build surviving the update. The old host remains recoverable until both
    # the new payload and Native Messaging registration have committed.
    if ($oldHostExists) {
        Move-Item -LiteralPath $hostDir -Destination $backupDir
        $oldHostMoved = $true
    }
    Move-Item -LiteralPath $stageDir -Destination $hostDir
    Move-Item -LiteralPath $manifestTemp -Destination $manifestPath -Force
    if (-not $SkipRegistry) {
        foreach ($key in $keys) {
            New-Item -Path $key -Force | Out-Null
            Set-Item -LiteralPath $key -Value $manifestPath
        }
    }
    $committed = $true
} catch {
    $originalError = $_.Exception.Message
    $rollbackErrors = [Collections.Generic.List[string]]::new()
    try {
        if ($oldHostMoved) {
            if (Test-Path -LiteralPath $hostDir) { Remove-Item -LiteralPath $hostDir -Recurse -Force }
            if (Test-Path -LiteralPath $backupDir) { Move-Item -LiteralPath $backupDir -Destination $hostDir }
        } elseif (-not $oldHostExists -and (Test-Path -LiteralPath $hostDir)) {
            Remove-Item -LiteralPath $hostDir -Recurse -Force
        }
    } catch { $rollbackErrors.Add("host directory: $($_.Exception.Message)") }
    try {
        if ($oldManifestExists) { [IO.File]::WriteAllBytes($manifestPath, $oldManifestBytes) }
        elseif (Test-Path -LiteralPath $manifestPath) { Remove-Item -LiteralPath $manifestPath -Force }
    } catch { $rollbackErrors.Add("native-host manifest: $($_.Exception.Message)") }
    if (-not $SkipRegistry) {
        foreach ($key in $keys) {
            try {
                $previous = $registryBefore[$key]
                if ($previous.exists) {
                    New-Item -Path $key -Force | Out-Null
                    Set-Item -LiteralPath $key -Value $previous.value
                } elseif (Test-Path -LiteralPath $key) {
                    $current = (Get-Item -LiteralPath $key).GetValue("")
                    if ($current -eq $manifestPath) { Remove-Item -LiteralPath $key -Force }
                }
            } catch { $rollbackErrors.Add("registry $key`: $($_.Exception.Message)") }
        }
    }
    if ($rollbackErrors.Count -gt 0) { throw "Native Host update failed: $originalError. Rollback also reported: $($rollbackErrors -join '; '). Preserve $backupDir for manual recovery." }
    throw
} finally {
    if (Test-Path -LiteralPath $stageDir) { Remove-Item -LiteralPath $stageDir -Recurse -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $manifestTemp) { Remove-Item -LiteralPath $manifestTemp -Force -ErrorAction SilentlyContinue }
}

if ($committed -and (Test-Path -LiteralPath $backupDir)) {
    try { Remove-Item -LiteralPath $backupDir -Recurse -Force }
    catch { Write-Warning "Native Host update succeeded, but the temporary previous-host directory could not be removed: $backupDir" }
}

if ($SkipRegistry) {
    Write-Host "Native host payload installed atomically; Native Messaging registry changes were skipped."
} else {
    Write-Host "Native host atomically replaced and registered for Chrome and Edge."
}
Write-Host "Preserved device ID: $deviceId"
Write-Host "Load unpacked extension: $(Join-Path $PSScriptRoot 'dist\extension')"
