# Build an installer for ONE school, with its license key inside. The school double-clicks it, clicks
# Install, and the system opens at the setup wizard with no key to type in.
#
#   powershell -ExecutionPolicy Bypass -File scripts\build-school-installer.ps1 -School "Al-Noor Grammar School"
#   ... -School "City School" -Years 2 -Campuses 2 -Note "invoice 114"
#   ... -School "City School" -Lifetime
#   ... -School "City School" -Expires 2027-12-31
#   ... -KeyFile C:\keys\renewal.txt        (use a key you already issued instead of a new one)
#
# Output: installer\output\SunlightSMS-Setup-<version>-<School-Name>.exe
# A new key is issued with scripts\license-tool.py and logged in license-vendor\issued.csv like any
# other. The program files are built once (scripts\build-installer.ps1) and reused for every school, so
# each school's installer then takes only about 15 seconds.
param(
    [string]$School,
    [int]$Years = 1,
    [string]$Expires,
    [switch]$Lifetime,
    [int]$Campuses = 0,
    [string]$Note,
    [string]$KeyFile,
    [switch]$Rebuild  # rebuild the program files first even if they look current
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
if (-not $School -and -not $KeyFile) { throw 'Give the school: -School "School name" (or -KeyFile with a key you issued before)' }
$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found (https://jrsoftware.org/isdl.php)" }

. (Join-Path $PSScriptRoot "signing.ps1")  # code signing, when installer\signing.json exists

Push-Location (Join-Path $root "backend")
$version = (& $py -c "from app.core.config import Settings; print(Settings().app_version)").Trim()
Pop-Location

# 1. Program files: reuse the last build when it is this version (and signed, if signing is set up).
$exe = Join-Path $root "build\pyinstaller\dist\sms-server\sms-server.exe"
$current = (Test-Path $exe) -and ((Get-Item $exe).VersionInfo.ProductVersion.Trim() -eq $version) -and
           (-not $sign -or (Get-AuthenticodeSignature $exe).SignerCertificate)
if ($Rebuild -or -not $current) {
    Write-Host "Building the program files for $version first (a few minutes)" -ForegroundColor Cyan
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot "build-installer.ps1")
    if ($LASTEXITCODE) { throw "build-installer.ps1 failed" }
}

# 2. The school's key: a new one, or the one given.
$keys = Join-Path $root "build\school-keys"
New-Item -ItemType Directory -Force $keys | Out-Null
if ($KeyFile) {
    # the file may hold the license tool's whole printout: take the key out of it
    $m = [regex]::Match((Get-Content $KeyFile -Raw), "SMS1\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
    if (-not $m.Success) { throw "No license key (SMS1.…) found in $KeyFile" }
    $key = $m.Value
} else {
    $tmp = Join-Path $keys "new.key"
    $toolArgs = @("issue", "--school", $School, "--key-file", $tmp)
    if ($Lifetime) { $toolArgs += "--lifetime" } elseif ($Expires) { $toolArgs += @("--expires", $Expires) } else { $toolArgs += @("--years", $Years) }
    if ($Campuses) { $toolArgs += @("--campuses", $Campuses) }
    if ($Note) { $toolArgs += @("--note", $Note) }
    & $py (Join-Path $PSScriptRoot "license-tool.py") @toolArgs
    if ($LASTEXITCODE) { throw "Issuing the key failed" }
    $key = (Get-Content $tmp -Raw).Trim()
    Remove-Item $tmp
}

# Read it back with the public key built into this program: proves the installed copy will accept it.
$env:SMS_LICENSE_KEY_TO_CHECK = $key
$info = & $py -c @"
import os, sys
sys.path.insert(0, r'$root\backend')
from app.core import license as lic
try:
    i = lic.decode(os.environ['SMS_LICENSE_KEY_TO_CHECK'])
except lic.LicenseError as e:
    sys.exit(f'KEY REJECTED: {e}')
state, _ = lic.state_of(i)
if state == 'expired':
    sys.exit(f'KEY REJECTED: it ended on {i.expires}')
print(i.id); print(i.school); print(i.expires or 'lifetime'); print(i.campuses or 'any')
"@
$code = $LASTEXITCODE
Remove-Item Env:\SMS_LICENSE_KEY_TO_CHECK
if ($code) { throw "This key cannot be used: $info" }
$id, $schoolName, $until, $campusCount = $info
$keyPath = Join-Path $keys "$id.key"
[System.IO.File]::WriteAllText($keyPath, $key + "`r`n")

# 3. The installer, with the key inside.
$slug = (($schoolName -replace "[^A-Za-z0-9]+", "-").Trim("-"))
if ($slug.Length -gt 40) { $slug = $slug.Substring(0, 40).Trim("-") }
if (-not $slug) { $slug = $id }
$shown = ($schoolName -replace '"', "") -replace "'", "''"  # for a Pascal string in sms.iss
Write-Host "Building the installer for $schoolName ($id)" -ForegroundColor Cyan
$isccArgs = @("/Q", "/DAppVersion=$version", "/DLicenseFile=$keyPath", "/DSchool=$shown", "/DOutputSuffix=-$slug") + (Get-IsccSignArgs)
& $iscc @isccArgs (Join-Path $root "installer\sms.iss")
if ($LASTEXITCODE) { throw "Inno Setup failed" }

$out = Get-Item (Join-Path $root "installer\output\SunlightSMS-Setup-$version-$slug.exe")
if ($sign) { Assert-Signed $out.FullName }
Write-Host ""
Write-Host "Installer for $schoolName" -ForegroundColor Green
Write-Host "  License $id, valid until $until, campuses: $campusCount"
Write-Host ("  {0} ({1:N1} MB)" -f $out.FullName, ($out.Length / 1MB))
if (-not $sign) { Write-Host "  Not signed: Windows will warn when the school runs it (see SELLING.md)." -ForegroundColor Yellow }
