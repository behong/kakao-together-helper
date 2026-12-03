param(
    [Parameter(Mandatory = $true)][string]$Path,
    [Parameter(Mandatory = $true)][string]$ExpectedThumbprint
)
$ErrorActionPreference = 'Stop'
$expected = $ExpectedThumbprint.Replace(' ', '').ToUpperInvariant()
if ($expected -notmatch '^[0-9A-F]{40}$') {
    throw 'Set the approved certificate thumbprint (40 hexadecimal characters).'
}
$executable = (Resolve-Path -LiteralPath $Path).Path
$signature = Get-AuthenticodeSignature -LiteralPath $executable
if ($signature.Status -ne 'Valid' -or -not $signature.SignerCertificate) {
    throw "A valid Authenticode signature is required. Status: $($signature.Status)"
}
if ($signature.SignerCertificate.Thumbprint.ToUpperInvariant() -ne $expected) {
    throw 'The signing certificate does not match the approved certificate.'
}
$versionInfo = (Get-Item -LiteralPath $executable).VersionInfo
if ($versionInfo.ProductName -ne 'KakaoTogether Helper') {
    throw 'The signed file has an unexpected product name.'
}
$digest = (Get-FileHash -LiteralPath $executable -Algorithm SHA256).Hash.ToLowerInvariant()
"$digest  KakaoTogetherV2.exe" | Set-Content -LiteralPath (Join-Path (Split-Path -Parent $executable) 'SHA256SUMS.txt') -Encoding ascii
Write-Host 'Signature, publisher certificate and product name verified; signed-file checksum generated.'
