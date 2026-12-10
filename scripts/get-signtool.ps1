# Download Microsoft's signtool.exe (and, with -TrustedSigning, the Azure Trusted Signing client) from
# nuget.org into build\tools, where build-installer.ps1 finds them. Only needed on a PC without the
# Windows SDK installed.
#
#   powershell -ExecutionPolicy Bypass -File scripts\get-signtool.ps1 [-TrustedSigning]
param([switch]$TrustedSigning)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
$tools = Join-Path $root "build\tools"
New-Item -ItemType Directory -Force $tools | Out-Null

function Get-NuGet([string]$id) {
    $lower = $id.ToLower()
    $versions = (Invoke-RestMethod "https://api.nuget.org/v3-flatcontainer/$lower/index.json").versions |
        Where-Object { $_ -notmatch "-" }  # stable releases only
    $v = $versions[-1]
    $dest = Join-Path $tools "$id.$v"
    if (Test-Path $dest) { Write-Host "$id $v already present"; return $dest }
    $pkg = Join-Path $tools "$id.$v.zip"
    Write-Host "Downloading $id $v from nuget.org"
    Invoke-WebRequest "https://api.nuget.org/v3-flatcontainer/$lower/$v/$lower.$v.nupkg" -OutFile $pkg
    Expand-Archive $pkg $dest
    Remove-Item $pkg
    return $dest
}

$sdk = Get-NuGet "Microsoft.Windows.SDK.BuildTools"
$st = Get-ChildItem $sdk -Recurse -Filter signtool.exe | Where-Object { $_.FullName -like "*\x64\*" } | Select-Object -First 1
$sig = Get-AuthenticodeSignature $st.FullName
if ($sig.Status -ne "Valid" -or $sig.SignerCertificate.Subject -notlike "*O=Microsoft Corporation*") {
    throw "signtool.exe is not signed by Microsoft; not using it"
}
Write-Host "signtool: $($st.FullName)" -ForegroundColor Green

if ($TrustedSigning) {
    $ts = Get-NuGet "Microsoft.Trusted.Signing.Client"
    $dlib = Get-ChildItem $ts -Recurse -Filter Azure.CodeSigning.Dlib.dll | Where-Object { $_.FullName -like "*\x64\*" } | Select-Object -First 1
    Write-Host "Trusted Signing dlib (put this path in installer\signing.json): $($dlib.FullName)" -ForegroundColor Green
}
