; Inno Setup script for the school installer. Built by scripts\build-installer.ps1, which passes
; /DAppVersion=<version>. Change the names below to your own brand before selling.
;
; What it does on a school PC:
;   - installs the program to Program Files\Sunlight SMS (the school's data goes to
;     C:\ProgramData\SunlightSMS and is never touched by an upgrade or uninstall)
;   - registers "Sunlight SMS Server" to start with Windows (as SYSTEM, restarts itself if it stops)
;   - optionally opens the chosen port in Windows Firewall so other PCs on the network can connect
;   - adds Start menu / desktop shortcuts that open the app in the browser, or, in the desktop
;     edition (/DDesktop), as the desktop program "Sunlight SMS.exe" with a window of its own

#define AppName "Sunlight School Management System"
#define ShortName "Sunlight SMS"
#define Publisher "Sunlight SMS"
#define TaskName "Sunlight SMS Server"
#define FirewallRule "Sunlight SMS"
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
; Per-school builds (scripts/build-school-installer.ps1) also pass:
;   /DLicenseFile=<key file>  the school's key, taken in by the program on its first start
;   /DSchool=<name>           shown on the "Ready to install" page
;   /DOutputSuffix=-<name>    added to the file name
#ifndef OutputSuffix
  #define OutputSuffix ""
#endif
; Desktop edition (build-installer.ps1 builds it too): same files, the shortcuts open the desktop
; program instead of the browser.
#ifdef Desktop
  #define OpenExe "Sunlight SMS.exe"
  #define OpenArg ""
  #define Edition "Desktop-"
#else
  #define OpenExe "sms-server.exe"
  #define OpenArg "--open"
  #define Edition ""
#endif

[Setup]
; AppId identifies the product to Windows: keep it the same forever, so new versions upgrade in place.
AppId={{36286CAD-060F-4EE4-AABD-D643C59BE42F}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#Publisher}
DefaultDirName={autopf}\{#ShortName}
DefaultGroupName={#ShortName}
DisableProgramGroupPage=yes
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=output
OutputBaseFilename=SunlightSMS-{#Edition}Setup-{#AppVersion}{#OutputSuffix}
SetupIconFile=sms.ico
UninstallDisplayIcon={app}\sms-server.exe
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
CloseApplications=no
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
#ifdef Sign
; build-installer.ps1 passes /DSign and the "sms" sign command when installer\signing.json exists
SignTool=sms
SignedUninstaller=yes
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "firewall"; Description: "Let other computers on the school network use it (opens the port in Windows Firewall)"; GroupDescription: "Network:"

[Files]
Source: "..\build\pyinstaller\dist\sms-server\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#ifdef LicenseFile
; the program takes it in on start and deletes it (it never shortens a license renewed since)
Source: "{#LicenseFile}"; DestDir: "{commonappdata}\SunlightSMS"; DestName: "license-bundled.key"; Flags: ignoreversion uninsneveruninstall
#endif

[Icons]
Name: "{group}\{#ShortName}"; Filename: "{app}\{#OpenExe}"; Parameters: "{#OpenArg}"; IconFilename: "{app}\{#OpenExe}"; Comment: "Open {#AppName}"
Name: "{group}\Uninstall {#ShortName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#ShortName}"; Filename: "{app}\{#OpenExe}"; Parameters: "{#OpenArg}"; IconFilename: "{app}\{#OpenExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#OpenExe}"; Parameters: "{#OpenArg}"; Description: "Open {#ShortName} now"; Flags: postinstall nowait skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\schtasks.exe"; Parameters: "/End /TN ""{#TaskName}"""; Flags: runhidden; RunOnceId: "StopTask"
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM sms-server.exe"; Flags: runhidden; RunOnceId: "KillServer"
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM ""Sunlight SMS.exe"""; Flags: runhidden; RunOnceId: "KillDesktop"
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /TN ""{#TaskName}"" /F"; Flags: runhidden; RunOnceId: "DeleteTask"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""{#FirewallRule}"""; Flags: runhidden; RunOnceId: "DeleteFirewall"

[Code]
var
  PortPage: TInputQueryWizardPage;

function DataDir: String;
begin
  Result := ExpandConstant('{commonappdata}\SunlightSMS');
end;

function ConfiguredPort: String;
var
  S: AnsiString;
  P, I: Integer;
begin
  Result := '8000';
  if LoadStringFromFile(DataDir + '\server.json', S) then
  begin
    P := Pos('"port"', S);
    if P > 0 then
    begin
      Result := '';
      I := P + 6;
      while (I <= Length(S)) and ((S[I] = ':') or (S[I] = ' ')) do I := I + 1;
      while (I <= Length(S)) and (S[I] >= '0') and (S[I] <= '9') do
      begin
        Result := Result + S[I];
        I := I + 1;
      end;
      if Result = '' then Result := '8000';
    end;
  end;
end;

procedure InitializeWizard;
begin
  PortPage := CreateInputQueryPage(wpSelectTasks, 'Network port',
    'Which port should the school server use?',
    'Other computers open the system at http://<this computer''s name or IP>:<port>. ' +
    'Keep 8000 unless another program already uses it.');
  PortPage.Add('Port:', False);
  PortPage.Values[0] := ConfiguredPort;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  N: Integer;
begin
  Result := True;
  if CurPageID = PortPage.ID then
  begin
    N := StrToIntDef(Trim(PortPage.Values[0]), 0);
    if (N < 1024) or (N > 65535) then
    begin
      MsgBox('Enter a port number between 1024 and 65535.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := '';
#ifdef School
  Result := 'Licensed to:' + NewLine + Space + '{#School}' + NewLine + NewLine;
#endif
  Result := Result + MemoDirInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then Result := Result + MemoTasksInfo + NewLine + NewLine;
  Result := Result + 'Network port:' + NewLine + Space + Trim(PortPage.Values[0]);
end;

procedure RunHidden(const Exe, Params: String);
var
  Code: Integer;
begin
  Exec(Exe, Params, '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

// Upgrades: stop the running server so its files can be replaced.
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  RunHidden(ExpandConstant('{sys}\schtasks.exe'), '/End /TN "{#TaskName}"');
  RunHidden(ExpandConstant('{sys}\taskkill.exe'), '/F /IM sms-server.exe');
  RunHidden(ExpandConstant('{sys}\taskkill.exe'), '/F /IM "Sunlight SMS.exe"');
  Sleep(1000);
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Port, Exe, Ps: String;
begin
  if CurStep <> ssPostInstall then Exit;
  Port := IntToStr(StrToIntDef(Trim(PortPage.Values[0]), 8000));
  ForceDirectories(DataDir);
  SaveStringToFile(DataDir + '\server.json',
    '{' + #13#10 + '  "port": ' + Port + ',' + #13#10 + '  "lan": true' + #13#10 + '}' + #13#10, False);

  // Start at boot as SYSTEM, with no time limit, and restart after a crash.
  Exe := ExpandConstant('{app}\sms-server.exe');
  Ps := '$a = New-ScheduledTaskAction -Execute ''' + Exe + ''';' +
        '$t = New-ScheduledTaskTrigger -AtStartup;' +
        '$p = New-ScheduledTaskPrincipal -UserId ''SYSTEM'' -LogonType ServiceAccount -RunLevel Highest;' +
        '$s = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 ' +
        '-RestartInterval (New-TimeSpan -Minutes 1) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable;' +
        'Register-ScheduledTask -TaskName ''{#TaskName}'' -Action $a -Trigger $t -Principal $p -Settings $s ' +
        '-Description ''Runs the {#AppName} server'' -Force | Out-Null';
  RunHidden(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -ExecutionPolicy Bypass -Command "' + Ps + '"');

  RunHidden(ExpandConstant('{sys}\netsh.exe'), 'advfirewall firewall delete rule name="{#FirewallRule}"');
  if WizardIsTaskSelected('firewall') then
    RunHidden(ExpandConstant('{sys}\netsh.exe'),
      'advfirewall firewall add rule name="{#FirewallRule}" dir=in action=allow protocol=TCP localport=' + Port +
      ' profile=domain,private program="' + Exe + '"');

  RunHidden(ExpandConstant('{sys}\schtasks.exe'), '/Run /TN "{#TaskName}"');
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if (CurUninstallStep = usPostUninstall) and not UninstallSilent then
    MsgBox('The program was removed. The school''s data (database, uploads, backups and license) was kept in ' +
      DataDir + '. Delete that folder yourself only if the data is no longer needed.', mbInformation, MB_OK);
end;
