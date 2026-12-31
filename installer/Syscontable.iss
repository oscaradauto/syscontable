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
RestartApplications=no
UninstallDisplayIcon={app}\Syscontable.exe

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Files]
Source: "..\dist\desktop\Syscontable.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\backend\SyscontableBackend.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "IniciarBackend.bat"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\.env.example"; DestDir: "{app}"; DestName: ".env"; Flags: onlyifdoesntexist

[Icons]
Name: "{autoprograms}\Syscontable"; Filename: "{app}\Syscontable.exe"
Name: "{autoprograms}\Iniciar API Syscontable"; Filename: "{app}\IniciarBackend.bat"

[Run]
Filename: "{app}\Syscontable.exe"; Parameters: "--after-update"; Flags: nowait skipifsilent

[Code]
var
  LegacySilentUpgrade: Boolean;

procedure InitializeWizard;
var
  I: Integer;
begin
  { Older releases launch the installer with /VERYSILENT. The new installer
    can show its own installation progress even on that first upgrade. }
  LegacySilentUpgrade := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/VERYSILENT') = 0 then
      LegacySilentUpgrade := True;
end;

procedure CurInstallProgressChanged(CurProgress, MaxProgress: Integer);
begin
  if LegacySilentUpgrade and not WizardForm.Visible then
  begin
    WizardForm.Caption := 'Actualizando Syscontable a la versión {#AppVersion}';
    WizardForm.Show;
  end;
end;

function SetProcessEnvironment(Name, Value: String): Integer;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  { ssDone is reached only after successful installation; the old updater
    also uses silent mode, so it receives this confirmation on its first upgrade. }
  if (CurStep = ssDone) and WizardSilent then
  begin
    if LegacySilentUpgrade then WizardForm.Hide;
    MsgBox('Sistema actualizado correctamente a la versión {#AppVersion}.' + #13#10 +
      'Pulsa Aceptar para reiniciar Syscontable y volver a Conexión SUNAT.',
      mbInformation, MB_OK);
    { The installer may inherit the old PyInstaller extraction environment.
      Force the new instance to extract its own files. }
    if SetProcessEnvironment('PYINSTALLER_RESET_ENVIRONMENT', '1') = 0 then
    begin
      MsgBox('No se pudo preparar el reinicio. Abre Syscontable desde el menú Inicio.',
        mbError, MB_OK);
      Exit;
    end;
    if not Exec(ExpandConstant('{app}\Syscontable.exe'), '--after-update',
      ExpandConstant('{app}'), SW_SHOWNORMAL, ewNoWait, ResultCode) then
      MsgBox('No se pudo reiniciar Syscontable. Abre la aplicación desde el menú Inicio.',
        mbError, MB_OK);
  end;
end;
