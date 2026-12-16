$ErrorActionPreference = "Stop"
$hostName = "io.pla.browser_companion"
$manifestPath = Join-Path $env:LOCALAPPDATA "PLA Browser Companion\native-host.json"
$keys = @("HKCU:\Software\Google\Chrome\NativeMessagingHosts\$hostName", "HKCU:\Software\Microsoft\Edge\NativeMessagingHosts\$hostName")
foreach ($key in $keys) {
    if ((Test-Path -LiteralPath $key) -and (Get-Item -LiteralPath $key).GetValue("") -eq $manifestPath) {
        Remove-Item -LiteralPath $key
    }
}
Write-Host "Native messaging registration removed. Remove the extension in the browser. Host files are retained; PLA Runtime is unaffected."
