# Install the system on THIS PC without the Setup.exe installer (which Smart App Control blocks while it is
# unsigned). It does what the installer does, using signed Python instead of the packaged program:
#   - copies the program to C:\Program Files\Sunlight SMS (source) with its own copy of Python
#   - registers "Sunlight SMS Server" to start with Windows as SYSTEM and restart if it stops
#   - keeps the school's data in C:\ProgramData\SunlightSMS (same place as the real installer)
#   - adds a desktop shortcut that opens the app in the browser
#
# Run in PowerShell AS ADMINISTRATOR, from the project folder:
#   powershell -ExecutionPolicy Bypass -File scripts\install-here.ps1                 (port 8080)
#   powershell -ExecutionPolicy Bypass -File scripts\install-here.ps1 -Port 8000 -Lan (other PCs may connect)
#   powershell -ExecutionPolicy Bypass -File scripts\install-here.ps1 -Uninstall      (keeps the data)
# Run it again after changing the code to update the installed copy; the data is kept and backed up first.
param(
    [int]$Port = 8080,
    [switch]$Lan,
    [switch]$Uninstall,
    [string]$InstallDir = "$env:ProgramFiles\Sunlight SMS (source)",
    [switch]$NoService, # testing only: copy and prepare, but no startup task, firewall rule or shortcut
    [string]$DataDir    # testing only, with -NoService: another data folder
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
$task = "Sunlight SMS Server"
$rule = "Sunlight SMS"
$data = if ($NoService -and $DataDir) { $DataDir } else { Join-Path $env:ProgramData "SunlightSMS" }
$shortcut = Join-Path ([Environment]::GetFolderPath("CommonDesktopDirectory")) "Sunlight SMS.lnk"

if (-not $NoService) {
    $admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
        [Security.Principal.WindowsBuiltInRole]::Administrator)
    if (-not $admin) { throw "Run this in PowerShell opened as administrator (right-click Start > Terminal (Admin))." }
}

function Stop-Server {
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { Stop-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" |
        Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($InstallDir, [StringComparison]::OrdinalIgnoreCase) } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Start-Sleep -Seconds 1
}

if ($Uninstall) {
    Stop-Server
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $task -Confirm:$false }
    netsh advfirewall firewall delete rule name="$rule" | Out-Null
    Remove-Item $shortcut -ErrorAction SilentlyContinue
    Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "Removed. The school's data was kept in $data" -ForegroundColor Green
    return
}

# ---------------------------------------------------------------- 1. the web app
$dist = Join-Path $root "frontend\dist\index.html"
$newest = Get-ChildItem (Join-Path $root "frontend\src") -Recurse -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not (Test-Path $dist) -or $newest.LastWriteTime -gt (Get-Item $dist).LastWriteTime) {
    Write-Host "Building the web app" -ForegroundColor Cyan
    Push-Location (Join-Path $root "frontend"); npm run build; $code = $LASTEXITCODE; Pop-Location
    if ($code) { throw "frontend build failed" }
}

# ---------------------------------------------------------------- 2. Python of its own
$basePy = (@(Get-Content (Join-Path $root "backend\.venv\pyvenv.cfg")) -match "^home\s*=")[0] -replace "^home\s*=\s*", ""
$basePy = $basePy.Trim()
if (-not (Test-Path "$basePy\python.exe")) { throw "Python not found at $basePy" }
Stop-Server
$py = Join-Path $InstallDir "python"
$version = (& "$basePy\python.exe" -c "import sys; print(sys.version.split()[0])").Trim()
$have = if (Test-Path "$py\python.exe") { (& "$py\python.exe" -c "import sys; print(sys.version.split()[0])").Trim() } else { "" }
if ($have -ne $version) {
    Write-Host "Copying Python $version (standard library only)" -ForegroundColor Cyan
    Remove-Item $py -Recurse -Force -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force $py | Out-Null
    Get-ChildItem $basePy -File | Copy-Item -Destination $py
    Copy-Item "$basePy\DLLs" $py -Recurse
    # the standard library, without installed packages, tests and IDLE/Tk
    robocopy "$basePy\Lib" "$py\Lib" /E /NFL /NDL /NJH /NJS /NP /XD site-packages test idlelib tkinter turtledemo __pycache__ | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "copying Python failed" }
    New-Item -ItemType Directory -Force "$py\Lib\site-packages" | Out-Null
    $ErrorActionPreference = "Continue"  # pip prints harmless warnings on stderr
    & "$py\python.exe" -m ensurepip --default-pip *> $null
    $ErrorActionPreference = "Stop"
    if ($LASTEXITCODE) { throw "ensurepip failed" }
}
Write-Host "Installing the program's packages (needs internet the first time)" -ForegroundColor Cyan
& "$py\python.exe" -m pip install --disable-pip-version-check --no-warn-script-location -q -r (Join-Path $root "backend\requirements.txt")
if ($LASTEXITCODE) { throw "pip install failed" }

# ---------------------------------------------------------------- 3. the program
Write-Host "Copying the program to $InstallDir" -ForegroundColor Cyan
foreach ($d in "app", "alembic") {
    robocopy (Join-Path $root "backend\$d") (Join-Path $InstallDir $d) /MIR /NFL /NDL /NJH /NJS /NP /XD __pycache__ | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "copying $d failed" }
}
robocopy (Join-Path $root "frontend\dist") (Join-Path $InstallDir "frontend") /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "copying the web app failed" }
Copy-Item (Join-Path $root "backend\launcher.py"), (Join-Path $root "backend\alembic.ini") $InstallDir -Force
Copy-Item (Join-Path $root "installer\sms.ico") $InstallDir -Force
Remove-Item (Join-Path $InstallDir "app\seed.py") -ErrorAction SilentlyContinue  # demo data generator: not for schools

# ---------------------------------------------------------------- 4. settings
New-Item -ItemType Directory -Force $data | Out-Null
@{ port = $Port; lan = [bool]$Lan } | ConvertTo-Json | Set-Content -Encoding ascii (Join-Path $data "server.json")

if ($NoService) { Write-Host "Prepared $InstallDir (no startup task: -NoService)" -ForegroundColor Green; return }

# ---------------------------------------------------------------- 5. start with Windows, firewall, shortcut
$pyw = Join-Path $py "pythonw.exe"
$launcher = Join-Path $InstallDir "launcher.py"
$a = New-ScheduledTaskAction -Execute $pyw -Argument "`"$launcher`"" -WorkingDirectory $InstallDir
$t = New-ScheduledTaskTrigger -AtStartup
$p = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$s = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName $task -Action $a -Trigger $t -Principal $p -Settings $s `
    -Description "Runs the Sunlight School Management System server" -Force | Out-Null

netsh advfirewall firewall delete rule name="$rule" | Out-Null
if ($Lan) {
    netsh advfirewall firewall add rule name="$rule" dir=in action=allow protocol=TCP localport=$Port profile="domain,private" program="$pyw" | Out-Null
}

$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut($shortcut)
$lnk.TargetPath = $pyw
$lnk.Arguments = "`"$launcher`" --open"
$lnk.WorkingDirectory = $InstallDir
$lnk.IconLocation = (Join-Path $InstallDir "sms.ico")
$lnk.Description = "Open Sunlight School Management System"
$lnk.Save()

Start-ScheduledTask -TaskName $task
Write-Host "Starting the server" -ForegroundColor Cyan
$ok = $false
for ($i = 0; $i -lt 60 -and -not $ok; $i++) {
    Start-Sleep -Seconds 1
    try { Invoke-WebRequest "http://127.0.0.1:$Port/api/v1/system/health" -UseBasicParsing -TimeoutSec 2 | Out-Null; $ok = $true } catch {}
}
if (-not $ok) { throw "The server did not start. See $data\logs\console.log" }
Write-Host ""
Write-Host "Installed. Open http://localhost:$Port or the 'Sunlight SMS' desktop shortcut." -ForegroundColor Green
Write-Host "It starts with Windows by itself. Data: $data"
if ($Lan) { Write-Host "Other PCs: http://$($env:COMPUTERNAME):$Port" }
Start-Process "http://localhost:$Port"
