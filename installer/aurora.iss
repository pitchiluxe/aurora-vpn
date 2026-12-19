#define AppName "Aurora VPN"
#define AppVersion "1.1.2"

[Setup]
AppId={{68184CD1-1D14-4DC2-BEE4-125BB594540B}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Aurora VPN
DefaultDirName={localappdata}\Programs\AuroraVPN
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.19045
OutputDir=..\release
OutputBaseFilename=AuroraVPN-Setup-{#AppVersion}-x64
SetupIconFile=..\aurora\assets\aurora.ico
UninstallDisplayIcon={app}\AuroraVPN.exe
WizardStyle=modern
WizardSizePercent=110
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
CloseApplicationsFilter=AuroraVPN.exe
RestartApplications=no
UninstallDisplayName={#AppName}
VersionInfoVersion=1.1.2.0
VersionInfoDescription=Aurora VPN Windows installer
InfoBeforeFile=install-notes.txt

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[InstallDelete]
; Remove only DLLs copied by the earlier broken package. Windows supplies these.
Type: files; Name: "{app}\_internal\api-ms-*.dll"
Type: files; Name: "{app}\_internal\ucrtbase.dll"
Type: files; Name: "{app}\_internal\icuuc.dll"
Type: files; Name: "{app}\_internal\icudt78.dll"

[Files]
Source: "..\dist\AuroraVPN\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\docs\TESTING.md"; DestDir: "{app}\docs"; Flags: ignoreversion

[Icons]
Name: "{group}\Aurora VPN"; Filename: "{app}\AuroraVPN.exe"; WorkingDir: "{app}"
Name: "{group}\Uninstall Aurora VPN"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Aurora VPN"; Filename: "{app}\AuroraVPN.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Registry]
; Created by the app only when the user enables "Start Aurora when I sign in".
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "AuroraVPN"; Flags: uninsdeletevalue dontcreatekey

[UninstallRun]
; Never leave Windows pointing at a public proxy after the app is gone.
Filename: "{app}\AuroraVPN.exe"; Parameters: "--restore-proxy"; Flags: runhidden; RunOnceId: "RestoreProxy"

[Run]
Filename: "{app}\AuroraVPN.exe"; Description: "Open Aurora VPN"; Flags: nowait postinstall skipifsilent
