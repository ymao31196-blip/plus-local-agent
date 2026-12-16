param(
    [Parameter(Mandatory=$true)][string]$Checkout,
    [Parameter(Mandatory=$true)][string]$SourceStage,
    [Parameter(Mandatory=$true)][string]$PeerStage,
    [switch]$Single
)
$ErrorActionPreference = 'Stop'
$build = (Resolve-Path (Join-Path $PSScriptRoot '..\build')).Path
$checkout = (Resolve-Path $Checkout).Path
$sourceStage = (Resolve-Path $SourceStage).Path
$peerStage = (Resolve-Path $PeerStage).Path
foreach ($p in @($checkout,$sourceStage,$peerStage)) {
    if (!$p.StartsWith($build+'\',[StringComparison]::OrdinalIgnoreCase)) {
        throw 'Only isolated browser_extension/build paths are allowed'
    }
}
$expected = 'ebbf2ba70da9ff79e6e98af772acf7556b36f907'
$revision = git -C $checkout rev-parse HEAD
if ($LASTEXITCODE -ne 0 -or $revision -ne $expected) { throw 'Unexpected checkout' }
$baseline = Get-Content -LiteralPath (Join-Path $sourceStage 'PLA_COS_STAGE.json') -Raw -Encoding UTF8 | ConvertFrom-Json
$stageMetadata = if ($Single) {'PLA_COS_SINGLE_STAGE.json'} else {'PLA_COS_PEER_STAGE.json'}
$peer = Get-Content -LiteralPath (Join-Path $peerStage $stageMetadata) -Raw -Encoding UTF8 | ConvertFrom-Json
if ($baseline.upstream_commit -ne $expected -or $peer.upstream_commit -ne $expected) {
    throw 'Mismatched source and peer build'
}
if (!(Test-Path -LiteralPath "$checkout\node_modules\.bin\vitest.cmd")) { throw 'Install locked test dependencies in the isolated checkout first' }
$fixture = Join-Path $checkout 'test\pla-peer-backend.test.ts'
$original = Join-Path $checkout 'test\bridge.test.ts'
$fragment = Join-Path $PSScriptRoot 'peer_backend_test_fragment.ts'
$generated = [IO.File]::ReadAllText($original) + [Environment]::NewLine + [IO.File]::ReadAllText($fragment)
if ((Test-Path $fixture) -and !([IO.File]::ReadAllText($fixture).Contains('PLA isolated peer: actual CoS worker'))) {
    throw 'Unrecognized test file; refusing to overwrite'
}
[IO.File]::WriteAllText($fixture,$generated,[Text.UTF8Encoding]::new($false))
$env:PLA_COS_STAGE = $sourceStage
$env:PLA_COS_PEER = $peerStage
$env:PLA_COS_PEER_TEST_SCRIPT = Join-Path $PSScriptRoot 'test_peer_e2e.cjs'
$env:PLA_COS_SINGLE_TEST = if ($Single) {'1'} else {'0'}
$env:CLF_BRIDGE_PORTS = '0'
$env:COS_TEST_RETRY = '0'
Push-Location $checkout
try {
    & "$checkout\node_modules\.bin\vitest.cmd" run test/pla-peer-backend.test.ts --maxWorkers=1 --reporter=dot -t 'PLA isolated peer:'
    $code = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $code
