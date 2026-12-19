; Inno Setup script for the Siri Samadhi office/central server.
; Build the server with PyInstaller first (see build_windows.ps1).

#ifndef AppSourceDir
  #define AppSourceDir "..\dist\SiriSamadhiServer"
#endif
#ifndef AppOutputDir
  #define AppOutputDir "..\dist\installers"
#endif

#define AppName "Siri Samadhi Dhamma School Server"
#define AppVersion "1.1.0"
#define AppPublisher "Siri Samadhi Dhamma School, Kandy"
#define AppExeName "SiriSamadhiServer.exe"

[Setup]
AppId={{9B2D6A5C-3E1A-4D2B-8E6F-3F72D4B8A911}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\SiriSamadhiServer
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir={#AppOutputDir}
OutputBaseFilename=SiriSamadhi-Server-Setup-{#AppVersion}
SetupIconFile=..\desktop\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
CloseApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "{#AppSourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "service.ps1"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\Siri Samadhi Server"; Filename: "{app}\{#AppExeName}"
Name: "{group}\Server data folder"; Filename: "{commonappdata}\SiriSamadhi\server"

[Run]
Filename: "{app}\{#AppExeName}"; Parameters: "--configure --config ""{commonappdata}\SiriSamadhi\server\config.json"" --params-file ""{tmp}\siri-server-params.json"""; Flags: runhidden waituntilterminated; StatusMsg: "Preparing the database and administrator account..."
Filename: "{sys}\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\service.ps1"" -Action install -ExePath ""{app}\{#AppExeName}"" -Port {code:GetPort}"; Flags: runhidden waituntilterminated; StatusMsg: "Configuring automatic startup..."
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Siri Samadhi Server"""; Flags: runhidden
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall add rule name=""Siri Samadhi Server"" dir=in action=allow protocol=TCP localport={code:GetPort}"; Flags: runhidden waituntilterminated; StatusMsg: "Allowing office computers on the local network..."

[UninstallRun]
Filename: "{sys}\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\service.ps1"" -Action uninstall -ExePath ""{app}\{#AppExeName}"""; Flags: runhidden waituntilterminated; RunOnceId: "RemoveServerService"
Filename: "{sys}\netsh.exe"; Parameters: "advfirewall firewall delete rule name=""Siri Samadhi Server"""; Flags: runhidden; RunOnceId: "RemoveFirewallRule"

[Code]
var
  RolePage: TInputOptionWizardPage;
  ConnPage: TInputQueryWizardPage;
  SyncPage: TInputQueryWizardPage;
  AdminPage: TInputQueryWizardPage;
  ParamsFile: String;

function IsCentral: Boolean;
begin
  Result := RolePage.Values[1];
end;

function GetRole(Param: String): String;
begin
  if IsCentral then
    Result := 'central'
  else
    Result := 'office';
end;

function GetPort(Param: String): String;
begin
  Result := Trim(ConnPage.Values[0]);
end;

function GetCentralUrl(Param: String): String;
begin
  if IsCentral then
    Result := ''
  else
    Result := Trim(SyncPage.Values[0]);
end;

function GetSiteId(Param: String): String;
begin
  if IsCentral then
    Result := ''
  else
    Result := Trim(SyncPage.Values[1]);
end;

function GetSiteToken(Param: String): String;
begin
  if IsCentral then
    Result := ''
  else
    Result := Trim(SyncPage.Values[2]);
end;

function GetLeaseSize(Param: String): String;
begin
  if IsCentral then
    Result := ''
  else
    Result := Trim(SyncPage.Values[3]);
end;

function GetAdminEmail(Param: String): String;
begin
  Result := Trim(AdminPage.Values[0]);
end;

function GetAdminPassword(Param: String): String;
begin
  Result := AdminPage.Values[1];
end;

function JsonEscape(const Value: String): String;
var
  I: Integer;
  Ch: Char;
begin
  Result := '';
  for I := 1 to Length(Value) do
  begin
    Ch := Value[I];
    if Ch = '\' then
      Result := Result + '\\'
    else if Ch = '"' then
      Result := Result + '\"'
    else if Ch = Chr(10) then
      Result := Result + '\n'
    else if Ch = Chr(13) then
      Result := Result + '\r'
    else if Ch = Chr(9) then
      Result := Result + '\t'
    else
      Result := Result + Ch;
  end;
end;

function JsonStringLine(const Key, Value: String; Last: Boolean): String;
begin
  Result := '  "' + Key + '": "' + JsonEscape(Value) + '"';
  if not Last then
    Result := Result + ',';
end;

procedure AddJsonLine(var Lines: TArrayOfString; var Count: Integer; const Line: String);
begin
  SetArrayLength(Lines, Count + 1);
  Lines[Count] := Line;
  Count := Count + 1;
end;

procedure InitializeWizard;
var
  DefaultValue: String;
begin
  RolePage := CreateInputOptionPage(
    wpSelectDir,
    'Server Role',
    'How will this server be used?',
    'An office server stores the local student records and synchronises with the central server. The central server is the online hub that receives changes from all offices.',
    True,
    False
  );
  RolePage.Add('Office server (local school office)', True);
  RolePage.Add('Central sync server (online hub)', False);
  if Lowercase(ExpandConstant('{param:ROLE|office}')) = 'central' then
  begin
    RolePage.Values[0] := False;
    RolePage.Values[1] := True;
  end;

  ConnPage := CreateInputQueryPage(
    RolePage.ID,
    'Server Connection',
    'Choose the port this server listens on',
    'Other office computers connect to this server using this port. The default 8000 is recommended.'
  );
  ConnPage.Add('Port number:', False);
  DefaultValue := ExpandConstant('{param:PORT|}');
  if Trim(DefaultValue) = '' then
    DefaultValue := '8000';
  ConnPage.Values[0] := DefaultValue;

  SyncPage := CreateInputQueryPage(
    ConnPage.ID,
    'Office Synchronization',
    'Connect this office to the central server (optional)',
    'Leave all four fields blank to use this server offline only. To sync, enter the central URL, site ID and site token supplied by your central administrator. Example central URL: https://sync.example.org'
  );
  SyncPage.Add('Central server URL:', False);
  SyncPage.Add('Site ID:', False);
  SyncPage.Add('Site token:', False);
  SyncPage.Add('Admission lease size (default 100):', False);
  SyncPage.Values[0] := ExpandConstant('{param:CENTRALURL|}');
  SyncPage.Values[1] := ExpandConstant('{param:SITEID|}');
  SyncPage.Values[2] := ExpandConstant('{param:SITETOKEN|}');
  SyncPage.Values[3] := ExpandConstant('{param:LEASESIZE|}');
  if Trim(SyncPage.Values[3]) = '' then
    SyncPage.Values[3] := '100';

  AdminPage := CreateInputQueryPage(
    SyncPage.ID,
    'Administrator Account',
    'Create the first administrator login',
    'This account is used to sign in to the system and manage students, users, backups and synchronization. Use a strong password of at least 8 characters.'
  );
  AdminPage.Add('Administrator email:', False);
  AdminPage.Add('Password:', True);
  AdminPage.Add('Confirm password:', True);
  DefaultValue := ExpandConstant('{param:ADMINEMAIL|}');
  if Trim(DefaultValue) = '' then
    DefaultValue := 'admin@school.local';
  AdminPage.Values[0] := DefaultValue;
  AdminPage.Values[1] := ExpandConstant('{param:ADMINPASSWORD|}');
  AdminPage.Values[2] := AdminPage.Values[1];
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := False;
  if PageID = SyncPage.ID then
    Result := IsCentral;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Port: Integer;
  Email, Password, Confirm, Url, SiteId, Token, LeaseText: String;
  Lease: Integer;
  LowerUrl: String;
  HasAny: Boolean;
begin
  Result := True;

  if CurPageID = ConnPage.ID then
  begin
    Port := StrToIntDef(Trim(ConnPage.Values[0]), 0);
    if (Port < 1) or (Port > 65535) then
    begin
      MsgBox('Please enter a valid port number between 1 and 65535.', mbError, MB_OK);
      Result := False;
    end;
    Exit;
  end;

  if CurPageID = SyncPage.ID then
  begin
    if IsCentral then
      Exit;
    Url := Trim(SyncPage.Values[0]);
    SiteId := Trim(SyncPage.Values[1]);
    Token := Trim(SyncPage.Values[2]);
    LeaseText := Trim(SyncPage.Values[3]);
    HasAny := (Url <> '') or (SiteId <> '') or (Token <> '');
    if HasAny then
    begin
      if (Url = '') or (SiteId = '') or (Token = '') then
      begin
        MsgBox('Enter all of the central URL, site ID and site token, or leave all of them blank for offline-only use.', mbError, MB_OK);
        Result := False;
        Exit;
      end;
      LowerUrl := Lowercase(Url);
      if (Copy(LowerUrl, 1, 8) <> 'https://') and
         (Copy(LowerUrl, 1, 17) <> 'http://localhost') and
         (Copy(LowerUrl, 1, 17) <> 'http://127.0.0.1') then
      begin
        MsgBox('The central server URL must start with https:// (except localhost for testing).', mbError, MB_OK);
        Result := False;
        Exit;
      end;
      Lease := StrToIntDef(LeaseText, 0);
      if (Lease < 1) or (Lease > 100000) then
      begin
        MsgBox('The admission lease size must be a positive whole number.', mbError, MB_OK);
        Result := False;
        Exit;
      end;
    end;
    Exit;
  end;

  if CurPageID = AdminPage.ID then
  begin
    Email := Trim(AdminPage.Values[0]);
    Password := AdminPage.Values[1];
    Confirm := AdminPage.Values[2];
    if (Pos('@', Email) < 2) or (Pos(' ', Email) > 0) then
    begin
      MsgBox('Please enter a valid administrator email address.', mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if Length(Password) < 8 then
    begin
      MsgBox('The administrator password must be at least 8 characters long.', mbError, MB_OK);
      Result := False;
      Exit;
    end;
    if Password <> Confirm then
    begin
      MsgBox('The passwords do not match.', mbError, MB_OK);
      Result := False;
      Exit;
    end;
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Lines: TArrayOfString;
  Count: Integer;
begin
  if CurStep = ssInstall then
  begin
    ParamsFile := ExpandConstant('{tmp}\siri-server-params.json');
    Count := 0;
    AddJsonLine(Lines, Count, '{');
    AddJsonLine(Lines, Count, JsonStringLine('role', GetRole(''), False));
    AddJsonLine(Lines, Count, JsonStringLine('host', '0.0.0.0', False));
    AddJsonLine(Lines, Count, '  "port": ' + GetPort('') + ',');
    if (not IsCentral) and (Trim(SyncPage.Values[0]) <> '') then
    begin
      AddJsonLine(Lines, Count, JsonStringLine('central_url', GetCentralUrl(''), False));
      AddJsonLine(Lines, Count, JsonStringLine('site_id', GetSiteId(''), False));
      AddJsonLine(Lines, Count, JsonStringLine('site_token', GetSiteToken(''), False));
      AddJsonLine(Lines, Count, '  "sync_enabled": true,');
      AddJsonLine(Lines, Count, '  "lease_size": ' + GetLeaseSize('') + ',');
    end;
    AddJsonLine(Lines, Count, JsonStringLine('admin_email', GetAdminEmail(''), False));
    AddJsonLine(Lines, Count, JsonStringLine('admin_password', GetAdminPassword(''), True));
    AddJsonLine(Lines, Count, '}');
    if not SaveStringsToUTF8File(ParamsFile, Lines, False) then
      MsgBox('Could not write the temporary server settings file.', mbError, MB_OK);
  end;
end;

procedure CurPageChanged(CurPageID: Integer);
var
  HostName: String;
begin
  if CurPageID = wpFinished then
  begin
    HostName := GetEnv('COMPUTERNAME');
    if HostName = '' then
      HostName := 'this-computer';
    if IsCentral then
    begin
      WizardForm.FinishedLabel.Caption :=
        'The central server is installed, running and set to start automatically.' + #13#10 + #13#10 +
        'Sign in from this computer or a remote browser at http://' + HostName + ':' + GetPort('') + #13#10 +
        'For internet use, place it behind HTTPS (see the deployment guide). Add each office location in System & Sync to get its site token.' + #13#10 + #13#10 +
        'Administrator login: ' + GetAdminEmail('');
    end
    else
    begin
      WizardForm.FinishedLabel.Caption :=
        'The office server is installed, running and set to start automatically.' + #13#10 + #13#10 +
        'On other office computers, install the desktop client and enter this server address:' + #13#10 +
        'http://' + HostName + ':' + GetPort('') + #13#10 + #13#10 +
        'Administrator login: ' + GetAdminEmail('') + #13#10 +
        'Data and automatic backups are stored in C:\ProgramData\SiriSamadhi\server.';
    end;
  end;
end;
