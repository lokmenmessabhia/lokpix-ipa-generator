; Inno Setup recipe. Run through packaging/build.ps1, which passes AppVersion and Dist.
#define AppName "LokPix IPA Generator"
#define AppExe AppName + ".exe"
#define AppUrl "https://github.com/lokmenmessabhia/lokpix-ipa-generator"

[Setup]
AppId={{B7D0B6E4-5B0E-4C39-9B0D-6A5E0F2C71D8}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
UninstallDisplayName={#AppName}
AppPublisher=LokPix
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}/issues
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
; Installs for the current user, so no administrator password is needed.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SetupIconFile=..\assets\lokpix.ico
UninstallDisplayIcon={app}\{#AppExe}
OutputDir=..\{#Dist}
OutputBaseFilename=LokPix-IPA-Generator-{#AppVersion}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "..\{#Dist}\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; AppUserModelID: "LokPix.IPAGenerator"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon; AppUserModelID: "LokPix.IPAGenerator"

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
