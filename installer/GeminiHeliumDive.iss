; Inno Setup 6 script for Gemini Helium Dive Windows Installer
; Per-user install (no administrator privileges required)

#define MyAppName "Gemini Helium Dive"
#define MyAppVersion "1.1.0"
#define MyAppPublisher "Gemini Helium Dive"
#define MyAppExeName "GeminiHeliumDive.exe"

[Setup]
AppId={{8D6B2A1E-5C3F-4B94-9E71-A2C8F0D14E55}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\Programs\GeminiHeliumDive
DefaultGroupName=Gemini Helium Dive
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist\installer
OutputBaseFilename=GeminiHeliumDive-Setup-{#MyAppVersion}
SetupIconFile=..\assets\gemini_helium_dive.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/fast
LZMANumBlockThreads=1
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\GeminiHeliumDive\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; IconFilename: "{app}\{#MyAppExeName}"

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
