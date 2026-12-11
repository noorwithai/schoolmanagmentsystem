# Build the school installers:
#   installer\output\SunlightSMS-Setup-<version>.exe           opens the app in the browser
#   installer\output\SunlightSMS-Desktop-Setup-<version>.exe   opens the app in its own window
#
#   powershell -ExecutionPolicy Bypass -File scripts\build-installer.ps1
#
# Needs: backend\.venv with requirements + PyInstaller (pip install -r backend\requirements-build.txt),
# Node for the frontend, and Inno Setup 6 (ISCC.exe). The version comes from backend\app\core\config.py.
#
# Code signing: when installer\signing.json exists (copy installer\signing.example.json; see SELLING.md),
# the program files, the installer and its uninstaller are signed with signtool.exe and checked.
# Without it the build still works but is unsigned: Smart App Control blocks it and SmartScreen warns.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root "backend\.venv\Scripts\python.exe"

if (-not (Test-Path (Join-Path $root "backend\app\core\license_public_key.py"))) {
    throw "No license public key. Run: backend\.venv\Scripts\python.exe scripts\license-tool.py init"
}
$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 not found (https://jrsoftware.org/isdl.php)" }

. (Join-Path $PSScriptRoot "signing.ps1")  # code signing, when installer\signing.json exists

# ---------------------------------------------------------------- build
Push-Location (Join-Path $root "backend")
$version = (& $py -c "from app.core.config import Settings; print(Settings().app_version)").Trim()
Pop-Location
Write-Host "Building version $version" -ForegroundColor Cyan

Write-Host "1/4 Frontend" -ForegroundColor Cyan
Push-Location (Join-Path $root "frontend")
npm run build
if ($LASTEXITCODE) { throw "frontend build failed" }
Pop-Location

Write-Host "2/4 Version resource" -ForegroundColor Cyan
$parts = ($version.Split(".") + @("0", "0", "0"))[0..3] -join ", "
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($parts), prodvers=($parts)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('ProductName', 'Sunlight School Management System'),
    StringStruct('FileDescription', 'Sunlight School Management System server'),
    StringStruct('FileVersion', '$version'),
    StringStruct('ProductVersion', '$version'),
    StringStruct('OriginalFilename', 'sms-server.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
"@ | Set-Content -Encoding utf8 (Join-Path $root "installer\version-info.txt")

Write-Host "3/4 Program (PyInstaller)" -ForegroundColor Cyan
& $py -m PyInstaller (Join-Path $root "installer\sms-server.spec") --noconfirm --clean `
    --distpath (Join-Path $root "build\pyinstaller\dist") --workpath (Join-Path $root "build\pyinstaller\work")
if ($LASTEXITCODE) { throw "PyInstaller failed" }
if ($sign) {
    # Smart App Control checks every program file that is loaded, not only sms-server.exe: sign each of
    # ours that its maker has not already signed (Python's own DLLs carry the Python Software Foundation's).
    $bins = @(Get-ChildItem (Join-Path $root "build\pyinstaller\dist\sms-server") -Recurse -Include *.exe, *.dll, *.pyd |
        Where-Object { (Get-AuthenticodeSignature $_.FullName).Status -ne "Valid" } | Select-Object -ExpandProperty FullName)
    Write-Host "Signing $($bins.Count) program files" -ForegroundColor Cyan
    Invoke-Sign $bins
}

Write-Host "4/4 Installer (Inno Setup)" -ForegroundColor Cyan
foreach ($edition in @("", "Desktop-")) {
    $isccArgs = @("/DAppVersion=$version") + (Get-IsccSignArgs)
    if ($edition) { $isccArgs += "/DDesktop" }
    & $iscc @isccArgs (Join-Path $root "installer\sms.iss")
    if ($LASTEXITCODE) { throw "Inno Setup failed" }

    $out = Get-ChildItem (Join-Path $root "installer\output\SunlightSMS-${edition}Setup-$version.exe")
    if ($sign) {
        Assert-Signed $out.FullName
        Write-Host ("Signed by: {0}" -f (Get-AuthenticodeSignature $out.FullName).SignerCertificate.Subject) -ForegroundColor Green
    }
    Write-Host ("Done: {0} ({1:N1} MB)" -f $out.FullName, ($out.Length / 1MB)) -ForegroundColor Green
}
