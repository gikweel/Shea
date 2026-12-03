#ifndef AppVersion
  #define AppVersion "0.1.1"
#endif

[Setup]
AppId={{1B7557C1-1881-4D14-8EC2-EA7078474B4F}
AppName=Shea
AppVersion={#AppVersion}
AppPublisher=Shea
DefaultDirName={autopf}\Shea
DefaultGroupName=Shea
OutputDir=..\..\dist
OutputBaseFilename=Shea-Windows-x64-Setup
ArchitecturesInstallIn64BitMode=x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\Shea.exe

[Files]
Source: "..\..\dist\Shea\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "MicrosoftEdgeWebView2Setup.exe"; Flags: dontcopy

[Icons]
Name: "{autoprograms}\Shea"; Filename: "{app}\Shea.exe"
Name: "{autodesktop}\Shea"; Filename: "{app}\Shea.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"

[Run]
Filename: "{app}\Shea.exe"; Description: "Launch Shea"; Flags: nowait postinstall skipifsilent

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  ExtractTemporaryFile('MicrosoftEdgeWebView2Setup.exe');
  if not Exec(
    ExpandConstant('{tmp}\MicrosoftEdgeWebView2Setup.exe'),
    '/silent /install',
    '',
    SW_HIDE,
    ewWaitUntilTerminated,
    ResultCode
  ) then
    Result := 'Could not start the Microsoft Edge WebView2 Runtime installer.'
  else if ResultCode <> 0 then
    Result := 'The Microsoft Edge WebView2 Runtime installer failed.'
  else
    Result := '';
end;