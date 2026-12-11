# Build an installer for ONE school, with its license key inside. The school double-clicks it, clicks
# Install, and the system opens at the setup wizard with no key to type in.
#
#   powershell -ExecutionPolicy Bypass -File scripts\build-school-installer.ps1 -School "Al-Noor Grammar School"
#   ... -School "City School" -Years 2 -Campuses 2 -Note "invoice 114"
#   ... -School "City School" -Lifetime
#   ... -School "City School" -Months 1
#   ... -School "City School" -Months 1 -NoGrace -Desktop
#                                           (read-only right after the month; the desktop-app installer)
#   ... -TrialDays 30                       (a trial for anyone: 30 days from installation on each PC)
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
    [int]$Months,
    [int]$TrialDays,
    [string]$Expires,
    [switch]$Lifetime,
    [int]$Campuses = 0,
    [string]$Note,
    [string]$KeyFile,
    [switch]$NoGrace,  # read-only right after the end date, without the usual grace days
    [switch]$Desktop,  # the desktop edition (Sunlight SMS.exe) instead of the browser one
    [switch]$Rebuild  # rebuild the program files first even if they look current
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"
if (-not $School -and -not $KeyFile -and -not $TrialDays) {
    throw 'Give the school: -School "School name" (or -TrialDays 30 for a trial, or -KeyFile with a key you issued before)'
}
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

# 1. Program files: reuse the last build when it is this version, no source file changed since, and it is
#    signed if signing is set up.
$exe = Join-Path $root "build\pyinstaller\dist\sms-server\sms-server.exe"
$current = (Test-Path $exe) -and ((Get-Item $exe).VersionInfo.ProductVersion.Trim() -eq $version) -and
           (-not $sign -or (Get-AuthenticodeSignature $exe).SignerCertificate)
if ($current) {
    $built = (Get-Item $exe).LastWriteTime
    $sources = @(Get-ChildItem (Join-Path $root "backend\app"), (Join-Path $root "backend\alembic"), (Join-Path $root "frontend\src"), (Join-Path $root "frontend\public") -Recurse -File |
        Where-Object { $_.FullName -notlike "*\__pycache__\*" }) +
        @(Get-Item (Join-Path $root "backend\launcher.py"), (Join-Path $root "frontend\index.html"), (Join-Path $root "installer\sms-server.spec"))
    $changed = $sources | Where-Object { $_.LastWriteTime -gt $built } | Select-Object -First 1
    if ($changed) {
        Write-Host "Source changed since the last build ($($changed.Name)): rebuilding the program files" -ForegroundColor Yellow
        $current = $false
    }
}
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
    $toolArgs = @("issue", "--key-file", $tmp)
    if ($School) { $toolArgs += @("--school", $School) }
    if ($TrialDays) { $toolArgs += @("--trial-days", $TrialDays) }
    elseif ($Lifetime) { $toolArgs += "--lifetime" }
    elseif ($Months) { $toolArgs += @("--months", $Months) }
    elseif ($Expires) { $toolArgs += @("--expires", $Expires) }
    else { $toolArgs += @("--years", $Years) }
    if ($Campuses) { $toolArgs += @("--campuses", $Campuses) }
    if ($NoGrace) { $toolArgs += "--no-grace" }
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
print(i.id); print(i.school)
print(f'{i.trial_days} days from installation (trial)' if i.trial_days else (f'until {i.expires}, then {i.grace_days} days grace' if i.expires else 'lifetime'))
print(i.campuses or 'any'); print(i.trial_days or '')
"@
$code = $LASTEXITCODE
Remove-Item Env:\SMS_LICENSE_KEY_TO_CHECK
if ($code) { throw "This key cannot be used: $info" }
$id, $schoolName, $until, $campusCount, $trial = $info
$keyPath = Join-Path $keys "$id.key"
[System.IO.File]::WriteAllText($keyPath, $key + "`r`n")

# 3. The installer, with the key inside.
$slug = if ($trial) { "Trial-$trial-days" } else { (($schoolName -replace "[^A-Za-z0-9]+", "-").Trim("-")) }
if ($slug.Length -gt 40) { $slug = $slug.Substring(0, 40).Trim("-") }
if (-not $slug) { $slug = $id }
$shown = ($schoolName -replace '"', "") -replace "'", "''"  # for a Pascal string in sms.iss
Write-Host "Building the installer for $schoolName ($id)" -ForegroundColor Cyan
$isccArgs = @("/Q", "/DAppVersion=$version", "/DLicenseFile=$keyPath", "/DSchool=$shown", "/DOutputSuffix=-$slug") + (Get-IsccSignArgs)
if ($Desktop) { $isccArgs += "/DDesktop" }
$edition = if ($Desktop) { "Desktop-" } else { "" }
& $iscc @isccArgs (Join-Path $root "installer\sms.iss")
if ($LASTEXITCODE) { throw "Inno Setup failed" }

$out = Get-Item (Join-Path $root "installer\output\SunlightSMS-${edition}Setup-$version-$slug.exe")
if ($sign) { Assert-Signed $out.FullName }
Write-Host ""
Write-Host "Installer for $schoolName" -ForegroundColor Green
Write-Host "  License $id, $until, campuses: $campusCount"
if ($trial) { Write-Host "  A trial: give it to anyone. Each PC gets $trial days from its first start, then it turns read-only." }
Write-Host ("  {0} ({1:N1} MB)" -f $out.FullName, ($out.Length / 1MB))
if (-not $sign) { Write-Host "  Not signed: Windows will warn when the school runs it (see SELLING.md)." -ForegroundColor Yellow }
