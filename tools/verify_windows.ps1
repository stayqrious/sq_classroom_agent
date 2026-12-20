# Check the publisher and the exact file approved by the release maintainer before running it.
param([Parameter(Mandatory)][string]$Path, [Parameter(Mandatory)][string]$Version, [switch]$SignPath)
$ErrorActionPreference = 'Stop'
$hash = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
if (!$SignPath -and ($env:SIGNED_WINDOWS_SHA256 -notmatch '^[0-9a-f]{64}$' -or $hash -ne $env:SIGNED_WINDOWS_SHA256)) {
    throw 'Windows file differs from the maintainer-approved SHA-256'
}
$sig = Get-AuthenticodeSignature -LiteralPath $Path
if ($sig.Status -ne 'Valid' -or !$sig.TimeStamperCertificate -or $sig.SignatureType -ne 'Authenticode') {
    throw 'A valid timestamped Authenticode signature is required'
}
$certHash = $sig.SignerCertificate.GetCertHashString([System.Security.Cryptography.HashAlgorithmName]::SHA256)
if ($env:WINDOWS_SIGNER_SHA256 -notmatch '^[0-9a-f]{64}$' -or $certHash -ne $env:WINDOWS_SIGNER_SHA256) {
    throw 'The Windows signing certificate does not match the approved publisher'
}
$info = (Get-Item -LiteralPath $Path).VersionInfo
if ($info.ProductName -ne 'StayQrious Classroom' -or $info.CompanyName -ne 'StayQrious' -or
    $info.ProductVersion -ne "$Version.0") { throw 'Unexpected signed product metadata' }
$actual = "$($info.FileMajorPart).$($info.FileMinorPart).$($info.FileBuildPart).$($info.FilePrivatePart)"
if ($actual -ne "$Version.0") { throw "Unexpected Windows release version $actual" }
Write-Host "Verified $actual signed by $($sig.SignerCertificate.Subject)"
