[CmdletBinding()]
param(
    [string]$SourceRoot,
    [string]$ExpectedSourceCommit,
    [string]$ExpectedInstallerSha256,
    [string]$ExpectedEvidenceSha256,
    [string]$ExpectedVersion,
    [string]$PublicKeyFile,
    [string]$PublicVerifier,
    [string]$ExpectedVerifierSha256,
    [switch]$UserWillSignLocally
)
# Run explicitly by the owner in an unrecorded, visible local PowerShell console.
# No password parameter, file, logging, remote shell or unattended signing.
$ErrorActionPreference = 'Stop'
if (-not $UserWillSignLocally -or $ExpectedVersion -ne '2.0.0' -or
    $ExpectedSourceCommit -cnotmatch '^[0-9a-f]{40}$' -or
    $ExpectedInstallerSha256 -cnotmatch '^[0-9a-f]{64}$' -or
    $ExpectedEvidenceSha256 -cnotmatch '^[0-9a-f]{64}$' -or
    $ExpectedVerifierSha256 -cnotmatch '^[0-9a-f]{64}$' -or
    -not $SourceRoot -or -not $PublicKeyFile -or -not $PublicVerifier) {
    throw 'No signing attempted. All explicit locked public inputs and local-owner switch are required.'
}
if ($Host.Name -ne 'ConsoleHost' -or [Console]::IsInputRedirected -or
    [Console]::IsOutputRedirected -or -not [Environment]::UserInteractive) {
    throw 'A real interactive local console with hidden Tauri password entry is required.'
}
$root = (Resolve-Path -LiteralPath $SourceRoot).Path
if ((Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path -ne $root) {
    throw 'Run the locked source checkout signing script.'
}
if ((& git.exe -C $root rev-parse HEAD).Trim() -ne $ExpectedSourceCommit -or
    $LASTEXITCODE -ne 0 -or @(& git.exe -C $root status --porcelain --untracked-files=all).Count) {
    throw 'Source checkout changed or dirty.'
}
foreach ($name in @('.pla-r5-build-workspace.json','DO_NOT_PUBLISH.txt')) {
    if (Test-Path -LiteralPath (Join-Path $root $name)) { throw 'Private/local test source is never signable.' }
}
$prep = Join-Path $root '.desktop-build\desktop-stable-preparation'
$dir = Join-Path $prep 'presign-do-not-publish'
$evidence = Join-Path $dir 'pre-signing-candidate.json'
$exe = Join-Path $dir 'PLA.Desktop_2.0.0_x64-setup.exe'
$sig = "$exe.sig"
$receipt = Join-Path $dir 'signature-verification.json'
function Digest([string]$p) { (Get-FileHash -LiteralPath $p -Algorithm SHA256).Hash.ToLowerInvariant() }
if ((Digest $evidence) -ne $ExpectedEvidenceSha256 -or
    (Digest $exe) -ne $ExpectedInstallerSha256) { throw 'Evidence or installer SHA-256 mismatch.' }
$e = Get-Content -LiteralPath $evidence -Raw -Encoding UTF8 | ConvertFrom-Json
$pin = 'a82541dd64fd111f19eb3423d3ad6a72d2ce0253c376b006829c755633cf16ca'
if ($e.version -ne $ExpectedVersion -or $e.source_commit -ne $ExpectedSourceCommit -or
    $e.installer -ne [IO.Path]::GetFileName($exe) -or $e.sha256 -ne $ExpectedInstallerSha256 -or
    $e.size_bytes -ne (Get-Item -LiteralPath $exe).Length -or $e.public_key_sha256 -ne $pin -or
    $e.release_channel -ne 'stable-pre-signing' -or $e.publishable -ne $false -or
    $e.updater_signature -ne $false -or
    $e.source_snapshot_sha256 -ne (Digest (Join-Path $prep 'source-snapshot.json')) -or
    $e.resource_evidence_sha256 -ne (Digest (Join-Path $prep 'resource-evidence.json')) -or
    $e.mcp_report_sha256 -ne (Digest (Join-Path $prep 'packaged-mcp-report.json'))) {
    throw 'Incomplete or altered pre-signing evidence.'
}
$public = (Resolve-Path -LiteralPath $PublicKeyFile).Path
$publicText = [IO.File]::ReadAllText($public,[Text.Encoding]::UTF8).Trim()
$pubSha = [Security.Cryptography.SHA256]::Create()
try { $keyHash = ([BitConverter]::ToString($pubSha.ComputeHash([Text.Encoding]::UTF8.GetBytes($publicText)))).Replace('-','').ToLowerInvariant() }
finally { $pubSha.Dispose() }
if ($keyHash -ne $pin) { throw 'Updater public key is not the previously reviewed 1.4 key.' }
$verify = (Resolve-Path -LiteralPath $PublicVerifier).Path
if ((Digest $verify) -ne $ExpectedVerifierSha256) { throw 'Public verifier hash is not the independently tested binary.' }
if ((Test-Path -LiteralPath $sig) -or (Test-Path -LiteralPath $receipt) -or
    (Test-Path -LiteralPath (Join-Path $dir 'latest.json'))) {
    throw 'Existing signing/feed evidence found. Do not replay or overwrite.'
}
$cli = Join-Path $root 'desktop\node_modules\@tauri-apps\cli\tauri.js'
$cliPackage = Get-Content -LiteralPath (Join-Path $root 'desktop\node_modules\@tauri-apps\cli\package.json') -Raw | ConvertFrom-Json
if ($cliPackage.version -ne '2.12.2' -or -not (Test-Path -LiteralPath $cli -PathType Leaf)) {
    throw 'Expected Tauri CLI 2.12.2 from the reviewed offline stage.'
}
$node = (Get-Command node.exe -CommandType Application).Source
Write-Host ('Verified Desktop 2.0.0 installer SHA256: ' + $ExpectedInstallerSha256)
Write-Host 'This signs only the reviewed local EXE; does not publish, upload, install or modify latest.json.'
if ((Read-Host 'Type SIGN 2.0.0 to continue') -cne 'SIGN 2.0.0') { return }
$secretVars = @('TAURI_SIGNING_PRIVATE_KEY','TAURI_SIGNING_PRIVATE_KEY_PATH',
                'TAURI_SIGNING_PRIVATE_KEY_PASSWORD','TAURI_PRIVATE_KEY','TAURI_KEY_PASSWORD')
foreach ($name in $secretVars) { [Environment]::SetEnvironmentVariable($name,$null,'Process') }
Add-Type -AssemblyName System.Windows.Forms
$picker = New-Object System.Windows.Forms.OpenFileDialog
$picker.Title = 'Select your existing Tauri updater private key (local only)'
$picker.Filter = 'Key files (*.key)|*.key|All files (*.*)|*.*'
$picker.CheckFileExists = $true
try {
    if ($picker.ShowDialog() -ne [Windows.Forms.DialogResult]::OK) { return }
    # Never display the selected path or the password. Tauri invokes its own
    # hidden local TTY password prompt; it alone reads the selected key.
    if ((Digest $exe) -ne $ExpectedInstallerSha256 -or (Digest $evidence) -ne $ExpectedEvidenceSha256) {
        throw 'Locked byte evidence changed before signing.'
    }
    $env:TAURI_SIGNING_PRIVATE_KEY_PATH = $picker.FileName
    & $node $cli signer sign --app-version $ExpectedVersion $exe
    if ($LASTEXITCODE -ne 0) { throw 'Tauri signing failed; do not replay without inspection.' }
} finally {
    $picker.Dispose()
    foreach ($name in $secretVars) { [Environment]::SetEnvironmentVariable($name,$null,'Process') }
}
if ((Digest $exe) -ne $ExpectedInstallerSha256 -or (Digest $evidence) -ne $ExpectedEvidenceSha256 -or
    -not (Test-Path -LiteralPath $sig -PathType Leaf)) { throw 'Expected unchanged EXE and detached signature.' }
if ((Digest $verify) -ne $ExpectedVerifierSha256) { throw 'Public verifier changed.' }
$checks = @(& $verify $public $sig $exe $ExpectedVersion ([IO.Path]::GetFileName($exe)))
$expectedChecks = @('signature_valid=true','content_tamper_rejected=true','trusted_comment_tamper_rejected=true','authenticated_version_match=true','authenticated_file_match=true')
if ($LASTEXITCODE -ne 0 -or ($checks -join '\n') -cne ($expectedChecks -join '\n')) {
    throw 'Detached signature verification/negative check failed; do not publish.'
}
$record = [ordered]@{
    version = $ExpectedVersion; source_commit = $ExpectedSourceCommit;
    installer = [IO.Path]::GetFileName($exe); installer_sha256 = $ExpectedInstallerSha256;
    evidence_sha256 = $ExpectedEvidenceSha256; signature_sha256 = (Digest $sig)
    public_key_sha256 = $pin; verifier_sha256 = $ExpectedVerifierSha256; signature_verified = $true; verifier_checks = $checks;
    publishable = $false
}
# Write only public evidence; absence of publication authorization remains explicit.
[IO.File]::WriteAllText($receipt,($record | ConvertTo-Json -Depth 5),[Text.UTF8Encoding]::new($false))
Write-Host 'Detached signature and in-memory tamper checks passed. Not yet published.'
