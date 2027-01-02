; The Windows installer. Built by build.ps1. For this user only, so it needs no administrator.
#ifndef Version
  #define Version "0.0.0"
#endif

[Setup]
AppId={{6F0B7C2E-7E2B-4E5B-9A57-2C7D6B8F4A11}
AppName=Prontus
AppVersion={#Version}
AppPublisher=Prontus
AppPublisherURL=https://tanmayarya29.github.io/prontus/
DefaultDirName={localappdata}\Programs\Prontus
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir=build\out
OutputBaseFilename=Prontus-Setup-{#Version}
SetupIconFile=Prontus\prontus.ico
UninstallDisplayIcon={app}\Prontus.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "startup"; Description: "Start Prontus when I sign in"
Name: "desktopicon"; Description: "Add a desktop shortcut"; Flags: unchecked

[Files]
Source: "build\app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[InstallDelete]
; An update starts from a clean engine, so nothing of the old version is left to be imported.
Type: filesandordirs; Name: "{app}\python"

[Icons]
Name: "{userprograms}\Prontus"; Filename: "{app}\Prontus.exe"; AppUserModelID: "Prontus.App"; Comment: "Say it, and your computer does it"
Name: "{userdesktop}\Prontus"; Filename: "{app}\Prontus.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Prontus"; ValueData: """{app}\Prontus.exe"""; Flags: uninsdeletevalue; Tasks: startup
; Removed on uninstall even when it was switched on later, inside Prontus.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Prontus"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\Prontus.exe"; Description: "Open Prontus"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM Prontus.exe /F"; Flags: runhidden; RunOnceId: "stop"

[UninstallDelete]
; Python writes its compiled files next to the code. Settings in %USERPROFILE%\.prontus are kept.
Type: filesandordirs; Name: "{app}"
