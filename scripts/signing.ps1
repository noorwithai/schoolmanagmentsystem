# Code-signing setup shared by build-installer.ps1 and build-school-installer.ps1 (dot-sourced; needs $root).
# Reads installer\signing.json when it exists (see SELLING.md) and defines $sign, $signtool, $signArgs,
# Assert-Signed, Invoke-Sign and Get-IsccSignArgs. Without the file $sign is $null and nothing is signed.

$signFile = Join-Path $root "installer\signing.json"
$sign = $null
if (Test-Path $signFile) {
    $sign = Get-Content $signFile -Raw | ConvertFrom-Json
    $signtool = @(
        $sign.signtool,
        (Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue |
            Sort-Object FullName -Descending | Select-Object -ExpandProperty FullName),
        (Get-ChildItem (Join-Path $root "build\tools") -Recurse -Filter signtool.exe -ErrorAction SilentlyContinue |
            Where-Object { $_.FullName -like "*\x64\*" } | Select-Object -ExpandProperty FullName)
    ) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
    if (-not $signtool) { throw "signtool.exe not found. Run: powershell -ExecutionPolicy Bypass -File scripts\get-signtool.ps1" }
    $desc = if ($sign.description) { $sign.description } else { "Sunlight School Management System" }
    switch ($sign.method) {
        "certificate" {
            if (-not $sign.thumbprint -or $sign.thumbprint -like "PUT-*") { throw "Set the certificate thumbprint in installer\signing.json" }
            $ts = if ($sign.timestamp_url) { $sign.timestamp_url } else { "http://timestamp.digicert.com" }
            $signArgs = @("sign", "/fd", "SHA256", "/sha1", ($sign.thumbprint -replace "\s", ""), "/tr", $ts, "/td", "SHA256", "/d", $desc)
        }
        "trusted-signing" {
            $t = $sign.trusted_signing
            $meta = Join-Path $root "build\trusted-signing-metadata.json"
            New-Item -ItemType Directory -Force (Split-Path $meta) | Out-Null
            @{ Endpoint = $t.endpoint; CodeSigningAccountName = $t.account; CertificateProfileName = $t.profile } |
                ConvertTo-Json | Set-Content -Encoding utf8 $meta
            $signArgs = @("sign", "/fd", "SHA256", "/tr", "http://timestamp.acs.microsoft.com", "/td", "SHA256", "/d", $desc,
                          "/dlib", $t.dlib, "/dmdf", $meta)
        }
        default { throw 'installer\signing.json: "method" must be "certificate" or "trusted-signing"' }
    }
    $verify = $sign.verify -ne $false  # false only when testing with a self-made certificate
    Write-Host "Signing with $($sign.method) ($signtool)" -ForegroundColor Cyan
} else {
    Write-Host "NOT SIGNING: installer\signing.json not found. Schools will see security warnings (see SELLING.md)." -ForegroundColor Yellow
}

function Assert-Signed([string]$file) {
    $s = Get-AuthenticodeSignature $file
    if (-not $s.SignerCertificate) { throw "Not signed: $file" }
    if ($verify -and $s.Status -ne "Valid") { throw "Signature on $file is not trusted: $($s.StatusMessage)" }
}

function Invoke-Sign([string[]]$files) {
    for ($i = 0; $i -lt $files.Count; $i += 20) {
        $batch = $files[$i..([Math]::Min($i + 19, $files.Count - 1))]
        & $signtool @signArgs @batch
        if ($LASTEXITCODE) { throw "Signing failed (signtool exit code $LASTEXITCODE)" }
    }
    foreach ($f in $files) { Assert-Signed $f }
}

# Inno Setup signs Setup.exe and the uninstaller itself with this command: $q is a quote, $f the file.
function Get-IsccSignArgs {
    if (-not $sign) { return @() }
    $cmd = (@($signtool) + $signArgs | ForEach-Object { if ($_ -match "\s") { '$q' + $_ + '$q' } else { $_ } }) -join " "
    return @("/DSign", ('/Ssms=' + $cmd + ' $f'))
}
