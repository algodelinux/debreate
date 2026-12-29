#include "..\..\build\windows\version.iss"

#define AppName "Debreate"
#define AppPublisher "Esteban Manuel Navas Martín"
#define AppURL "https://github.com/algodelinux/debreate"

[Setup]
AppId={{6F2D47D2-DAB6-4F3B-9E52-9A74C91E2B10}
AppName={#AppName}
AppVersion={#DebreateVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
DefaultDirName={localappdata}\Debreate
DefaultGroupName=Debreate
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\build\windows
OutputBaseFilename=Debreate-{#DebreateVersion}-Setup
SetupIconFile=..\..\build\windows\Debreate.ico
UninstallDisplayIcon={app}\Debreate.exe
UninstallDisplayName={#AppName} {#DebreateVersion}
VersionInfoVersion={#DebreateVersion}.0
MinVersion=10.0
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\..\build\windows\dist\Debreate\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Debreate"; Filename: "{app}\Debreate.exe"; IconFilename: "{app}\Debreate.exe"
Name: "{group}\Configure WSL"; Filename: "{app}\configure-wsl.cmd"
Name: "{group}\WSL instructions"; Filename: "{app}\README-WSL.md"
Name: "{autodesktop}\Debreate"; Filename: "{app}\Debreate.exe"; IconFilename: "{app}\Debreate.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\configure-wsl.cmd"; Description: "Configure the Debian WSL build tools"; Flags: postinstall skipifsilent
Filename: "{app}\Debreate.exe"; Description: "{cm:LaunchProgram,Debreate}"; Flags: nowait postinstall skipifsilent
