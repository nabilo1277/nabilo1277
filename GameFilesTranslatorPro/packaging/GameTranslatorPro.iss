; Inno Setup 6 script — per-user installer (no admin rights required).
; Build:  python packaging/build_package.py   (or)   iscc packaging/GameTranslatorPro.iss
; Output: dist_installer\GameFilesTranslatorPro-Setup-<version>.exe
;
; Design notes:
;  * Per-user install into %LOCALAPPDATA%\Programs (no UAC).
;  * Since 3.8.1 the app writes NOTHING next to the exe: settings, patterns,
;    glossary and TM live in %APPDATA%\GameFilesTranslatorPro, logs and models
;    in %LOCALAPPDATA%\GameFilesTranslatorPro (see utils/app_paths.py).
;    They survive upgrades and uninstall. A portable.txt beside the exe keeps
;    everything in {app} instead.
;  * The .json files below are only shipped defaults (copied once on first run).

#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

#define MyAppName "Game Files Translator Pro"
#define MyAppExeName "GameTranslatorPro.exe"
#define MyAppId "{{8F1C4A52-3E77-4C1B-9E2D-5B7A16C0D9F3}"

[Setup]
AppId={#MyAppId}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
VersionInfoVersion={#MyAppVersion}
AppPublisher=Xmaghrabi
AppContact=nmohnini@gmail.com
AppCopyright=Copyright (c) 2026 Xmaghrabi - All rights reserved
AppPublisherURL=mailto:nmohnini@gmail.com
AppSupportURL=mailto:nmohnini@gmail.com
DefaultDirName={localappdata}\Programs\Game Files Translator Pro
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist_installer
OutputBaseFilename=GameFilesTranslatorPro-Setup-{#MyAppVersion}
SetupIconFile=app.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
AllowNoIcons=yes
; Publisher/copyright shown in Add/Remove Programs and the installer's version resource.
; No licence page yet: ships without a third-party attribution file (add one when relevant).

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
; Arabic UI is optional. If your Inno Setup has Arabic.isl, uncomment:
; Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Remove stale files from a previous version so upgrades cannot mix old DLLs.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
; Frozen application (onedir). Everything PyInstaller produced.
Source: "..\dist\GameTranslatorPro\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; User-editable data lives next to the exe, NOT inside _internal, so the
; runtime hook and the app both find it. onlyifdoesntexist protects edits.
Source: "..\glossary.json";          DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\custom_protection.json"; DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall
Source: "..\json_patterns.json";     DestDir: "{app}"; Flags: onlyifdoesntexist uninsneveruninstall

[Dirs]
Name: "{app}\resources"; Permissions: users-modify

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}";  Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#MyAppName}}"; Flags: nowait postinstall skipifsilent
