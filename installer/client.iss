; Inno Setup script for the Siri Samadhi desktop client.
; Build the client with PyInstaller first (see build_windows.ps1).

#ifndef AppSourceDir
  #define AppSourceDir "..\dist\SiriSamadhiClient"
#endif
#ifndef AppOutputDir
  #define AppOutputDir "..\dist\installers"
#endif

#define AppName "Siri Samadhi Dhamma School"
#define AppVersion "1.1.0"
#define AppPublisher "Siri Samadhi Dhamma School, Kandy"
#define AppExeName "SiriSamadhiClient.exe"

[Setup]
AppId={{4E7B2B40-8A4F-4C2A-9C6E-6A0B1D6D2C10}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
DefaultDirName={autopf}\SiriSamadhiClient
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
OutputDir={#AppOutputDir}
OutputBaseFilename=SiriSamadhi-Client-Setup-{#AppVersion}
SetupIconFile=..\desktop\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"; Flags: checkedonce

[Files]
Source: "{#AppSourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
; Save the office server address into the signed-in user's profile.
Filename: "{app}\{#AppExeName}"; Parameters: "--configure --server-url ""{code:GetServerUrl}"""; Flags: runhidden waituntilterminated runasoriginaluser; StatusMsg: "Saving the office server address..."
Filename: "{app}\{#AppExeName}"; Description: "Launch Siri Samadhi Dhamma School"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM {#AppExeName} /F"; Flags: runhidden ignoreerrors; RunOnceId: "StopClient"

[Code]
var
  ServerPage: TInputQueryWizardPage;

function GetServerUrl(Param: String): String;
begin
  Result := ServerPage.Values[0];
end;

procedure InitializeWizard;
var
  DefaultUrl: String;
begin
  ServerPage := CreateInputQueryPage(
    wpSelectDir,
    'Office Server',
    'Where is the office server?',
    'Enter the address of the school''s office server. Ask your administrator if you are not sure. For a single-computer setup leave the default.'
  );
  ServerPage.Add('Office server address:', False);

  DefaultUrl := ExpandConstant('{param:SERVERURL|}');
  if Trim(DefaultUrl) = '' then
    DefaultUrl := 'http://localhost:8000';
  ServerPage.Values[0] := DefaultUrl;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = ServerPage.ID then
  begin
    if Trim(ServerPage.Values[0]) = '' then
    begin
      MsgBox('Please enter the office server address.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;
