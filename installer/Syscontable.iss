#define AppName "Syscontable"
#define AppVersion GetEnv("SYSCONTABLE_VERSION")
#define Publisher "Syscontable"

[Setup]
AppId={{B8D11A22-9F43-4F36-9A81-1B5B7C10A101}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#Publisher}
DefaultDirName={localappdata}\Programs\Syscontable
DefaultGroupName=Syscontable
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist\installer
OutputBaseFilename=Syscontable-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=yes
UninstallDisplayIcon={app}\Syscontable.exe

[Files]
Source: "..\dist\desktop\Syscontable.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\backend\SyscontableBackend.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "IniciarBackend.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\.env.example"; DestDir: "{app}"; DestName: ".env.example"; Flags: onlyifdoesntexist

[Icons]
Name: "{autoprograms}\Syscontable"; Filename: "{app}\Syscontable.exe"
Name: "{autoprograms}\Iniciar API Syscontable"; Filename: "{app}\IniciarBackend.bat"

[Run]
Filename: "{app}\Syscontable.exe"; Flags: nowait
