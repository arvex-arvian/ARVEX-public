; One-click Windows installer for ARVEX (#332), built with Inno Setup 6 (free).
; Build it with:  python scripts\build_installer.py
; That stages the app files in build\installer\stage and passes AppVersion and StageDir here.
;
; Installs for the signed-in user only (no admin prompt) into %LOCALAPPDATA%\Programs\ARVEX, runs
; scripts\setup.ps1 there (Python environment, packages, the offline voice), can save the Anthropic
; key into .env, and adds Start menu and desktop shortcuts. Installing again over it updates the
; app files and keeps .env, data\ (memories, notes, settings) and the downloaded voice.
; Uninstalling removes the app and its Python environment but leaves .env and data\.
;
; The offline installer (#92) is this script with Offline defined (build_installer.py --offline). It keeps the
; same AppId, so either installer updates the other. It runs setup.ps1 -Offline, which installs from
; {app}\offline with no internet and deletes it afterwards; the models it brings stay in {app}\models.
; Span (--span) turns on disk spanning: setup .exe plus .bin files kept in one folder.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef StageDir
  #define StageDir "..\build\installer\stage"
#endif

[Setup]
AppId={{6B0F2B7E-8E0A-4C5E-9A57-2F3E1C9D4A11}
AppName=ARVEX
AppVersion={#AppVersion}
AppPublisher=Dilshan
DefaultDirName={localappdata}\Programs\ARVEX
DefaultGroupName=ARVEX
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\build\installer
#ifdef Offline
OutputBaseFilename=ARVEX-Offline-Setup-{#AppVersion}
; While it installs: the unpacked bundle, the Python environment and a second copy of the model in Ollama's store.
ExtraDiskSpaceRequired=5000000000
#ifdef Span
DiskSpanning=yes
DiskSliceSize=max
#endif
#else
OutputBaseFilename=ARVEX-Setup-{#AppVersion}
#endif
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayName=ARVEX
LicenseFile={#StageDir}\LICENSE
SetupLogging=yes

[Tasks]
Name: "desktopicon"; Description: "Put an ARVEX shortcut on the desktop"; GroupDescription: "Shortcuts:"

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ARVEX"; Filename: "{app}\scripts\run.bat"; WorkingDir: "{app}"; Comment: "Start ARVEX"
Name: "{group}\ARVEX setup check"; Filename: "{app}\.venv\Scripts\python.exe"; Parameters: "-m arvex --check"; WorkingDir: "{app}"
Name: "{group}\ARVEX settings (.env)"; Filename: "notepad.exe"; Parameters: """{app}\.env"""; WorkingDir: "{app}"
Name: "{group}\Uninstall ARVEX"; Filename: "{uninstallexe}"
Name: "{userdesktop}\ARVEX"; Filename: "{app}\scripts\run.bat"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
#ifdef Offline
; Everything comes from {app}\offline: Python, the packages, Ollama and its model. No winget, no downloads.
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\setup.ps1"" -Offline -PauseOnError"; WorkingDir: "{app}"; StatusMsg: "Setting up Python, ARVEX's packages and the local brain from this installer (up to 10 minutes)..."; Flags: waituntilterminated
#else
; The same setup a developer runs by hand. -InstallPython fetches Python 3.12 with winget when none is installed.
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\scripts\setup.ps1"" -InstallPython -PauseOnError"; WorkingDir: "{app}"; StatusMsg: "Setting up Python and ARVEX's packages (a few minutes the first time)..."; Flags: waituntilterminated
#endif
Filename: "{app}\scripts\run.bat"; WorkingDir: "{app}"; Description: "Start ARVEX now"; Flags: postinstall nowait skipifsilent shellexec

[UninstallDelete]
; Things setup made, not your settings: .env and data\ stay.
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\models"
Type: filesandordirs; Name: "{app}\logs"
Type: filesandordirs; Name: "{app}\offline"

[Code]
var
  KeyPage: TInputQueryWizardPage;

procedure InitializeWizard;
begin
#ifdef Offline
  KeyPage := CreateInputQueryPage(wpSelectTasks, 'Your Anthropic API key (optional)',
    'ARVEX thinks with the local brain on this PC, so no key is needed. Add one now or later to use Claude too.',
#else
  KeyPage := CreateInputQueryPage(wpSelectTasks, 'Your Anthropic API key',
    'ARVEX uses Claude to think. Paste your key, or leave it blank and add it later.',
#endif
    'Get a key at https://console.anthropic.com/ (it starts with sk-ant-). It is saved only in the .env file on this PC. ' +
    'Already set up? Leave it blank and your saved key stays.');
  KeyPage.Add('API key:', True);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Key: String;
begin
  Result := True;
  if CurPageID = KeyPage.ID then
  begin
    Key := Trim(KeyPage.Values[0]);
    if (Key <> '') and ((Pos(' ', Key) > 0) or (Pos('=', Key) > 0) or (Length(Key) < 20)) then
    begin
      MsgBox('That does not look like an API key. Paste the whole key, or leave it blank.', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

{ Writes the key into .env, only where the key line is still empty, so a saved key is never replaced. }
procedure SaveKey(Key: String);
var
  Lines: TArrayOfString;
  EnvFile, Source: String;
  I: Integer;
  Changed: Boolean;
begin
  if Key = '' then
    Exit;
  EnvFile := ExpandConstant('{app}\.env');
  Source := EnvFile;
  if not FileExists(Source) then
    Source := ExpandConstant('{app}\.env.example');
  if not LoadStringsFromFile(Source, Lines) then
    Exit;
  Changed := False;
  for I := 0 to GetArrayLength(Lines) - 1 do
  begin
    if Trim(Lines[I]) = 'ANTHROPIC_API_KEY=' then
    begin
      Lines[I] := 'ANTHROPIC_API_KEY=' + Key;
      Changed := True;
    end;
  end;
  if Changed or (Source <> EnvFile) then
    SaveStringsToUTF8File(EnvFile, Lines, False);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
    SaveKey(Trim(KeyPage.Values[0]));
end;
