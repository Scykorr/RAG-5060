; RAG5060 Windows Setup — Inno Setup 6 (zero-touch L1j).
; Сборка: ISCC /DMyAppVersion=… packaging\rag5060.iss
; Перед ISCC: packaging\stage-app.ps1 → dist\stage\app

#define MyAppName "RAG5060"
#ifndef MyAppVersion
  #define MyAppVersion "0.3.0-dev"
#endif
#ifndef MyAppVersionFull
  #define MyAppVersionFull "0.3.0-dev"
#endif
#ifndef MyAppVersionQuad
  #define MyAppVersionQuad "0.3.0.0"
#endif
#ifndef SetupBaseName
  #define SetupBaseName "RAG5060-Setup-0.3.0-dev"
#endif

[Setup]
; AppId fixed since v0.2.0 — do not change (same upgrade identity)
AppId={{B7E2A91F-4C38-4D6A-9E1B-8F0C2A5D7E33}}
AppName={#MyAppName}
AppVersion={#MyAppVersionFull}
VersionInfoVersion={#MyAppVersionQuad}
AppPublisher=RAG5060
DefaultDirName=D:\RAG5060
; DisableDirPage not set → Inno shows folder page on clean install; upgrades reuse prior AppId path.
DefaultGroupName=RAG5060
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
OutputDir=..\dist\installer
OutputBaseFilename={#SetupBaseName}
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Always request UAC elevation (install to D:\, Docker/services). Do not allow lowest override.
PrivilegesRequired=admin
; No PrivilegesRequiredOverridesAllowed → silent/lowest cannot skip elevation.
WizardStyle=modern
UninstallDisplayName=RAG5060
InfoBeforeFile=README-SMARTSCREEN.txt
CloseApplications=no

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "autostart"; Description: "Автозапуск RAG при входе в Windows"; GroupDescription: "Дополнительно:"; Flags: unchecked
Name: "desktopicon"; Description: "Ярлык «RAG-5060» на рабочем столе (открыть UI одним кликом)"; GroupDescription: "Дополнительно:"; Flags: checkedonce
Name: "firewalllan"; Description: "Открыть порт UI в брандмауэре (доступ из LAN)"; GroupDescription: "Дополнительно:"; Flags: unchecked
Name: "removedata"; Description: "При удалении также стереть data\, inbox\, backups\ (опасно)"; GroupDescription: "Удаление:"; Flags: unchecked

[Dirs]
Name: "{app}\data\postgres"; Flags: uninsneveruninstall
Name: "{app}\data\qdrant"; Flags: uninsneveruninstall
Name: "{app}\data\valkey"; Flags: uninsneveruninstall
Name: "{app}\data\rag"; Flags: uninsneveruninstall
Name: "{app}\inbox\processed"; Flags: uninsneveruninstall
Name: "{app}\inbox\failed"; Flags: uninsneveruninstall
Name: "{app}\models"; Flags: uninsneveruninstall
Name: "{app}\backups"; Flags: uninsneveruninstall
Name: "{app}\logs"; Flags: uninsneveruninstall
Name: "{app}\offline"; Flags: uninsneveruninstall
Name: "{app}\config"; Flags: uninsneveruninstall

[Files]
Source: "..\dist\stage\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "data-keep.txt"; DestDir: "{app}\data"; Flags: ignoreversion uninsneveruninstall
Source: "data-keep.txt"; DestDir: "{app}\inbox"; Flags: ignoreversion uninsneveruninstall
Source: "data-keep.txt"; DestDir: "{app}\backups"; Flags: ignoreversion uninsneveruninstall
Source: "data-keep.txt"; DestDir: "{app}\config"; Flags: ignoreversion uninsneveruninstall

[Icons]
; Пуск — без видимой консоли (Hidden + Open/Stop/Doctor wrappers)
Name: "{group}\RAG-5060 — Открыть"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\scripts\windows\Open-Rag.ps1"" -InstallRoot ""{app}"""; WorkingDir: "{app}\app"; IconFilename: "{sys}\shell32.dll"; IconIndex: 13
Name: "{group}\RAG5060 — Запустить"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\scripts\windows\Open-Rag.ps1"" -InstallRoot ""{app}"" -NoBrowser"; WorkingDir: "{app}\app"
Name: "{group}\RAG5060 — Остановить"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\scripts\windows\Stop-Rag.ps1"" -InstallRoot ""{app}"""; WorkingDir: "{app}\app"
Name: "{group}\RAG5060 — Папка inbox"; Filename: "{win}\explorer.exe"; Parameters: """{code:GetInboxDir}"""
Name: "{group}\RAG5060 — Диагностика"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\scripts\windows\Show-DoctorReport.ps1"" -InstallRoot ""{app}"""; WorkingDir: "{app}\app"
Name: "{group}\RAG5060 — Проверить обновления"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\scripts\update.ps1"" -InstallRoot ""{app}"""; WorkingDir: "{app}\app"
Name: "{group}\Удалить RAG5060"; Filename: "{uninstallexe}"
; Рабочий стол — один клик «RAG-5060»
Name: "{autodesktop}\RAG-5060"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\scripts\windows\Open-Rag.ps1"" -InstallRoot ""{app}"""; WorkingDir: "{app}\app"; Tasks: desktopicon; IconFilename: "{sys}\shell32.dll"; IconIndex: 13
Name: "{autodesktop}\RAG5060 — inbox"; Filename: "{win}\explorer.exe"; Parameters: """{code:GetInboxDir}"""; Tasks: desktopicon

[Registry]
Root: HKLM; Subkey: "Software\RAG5060"; ValueType: string; ValueName: "InstallDir"; ValueData: "{app}"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\RAG5060"; ValueType: string; ValueName: "AppPath"; ValueData: "{app}\app"
Root: HKLM; Subkey: "Software\RAG5060"; ValueType: string; ValueName: "DataRoot"; ValueData: "{code:GetDataRoot}"
Root: HKLM; Subkey: "Software\RAG5060"; ValueType: string; ValueName: "UiPort"; ValueData: "{code:GetUiPort}"
Root: HKLM; Subkey: "Software\RAG5060"; ValueType: string; ValueName: "Version"; ValueData: "{#MyAppVersion}"
Root: HKLM; Subkey: "Software\RAG5060"; ValueType: string; ValueName: "ComposeProjectName"; ValueData: "{code:GetComposeProject}"
; Autostart is NOT written here under elevated admin HKCU (wrong user under UAC).
; See [Run] Register-Autostart.ps1 with runasoriginaluser → interactive user who launched Setup.

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\app\packaging\install-from-setup.ps1"" -InstallRoot ""{app}"" -DataRoot ""{code:GetDataRoot}"" -InboxPath ""{code:GetInboxDir}"" -FastaggUrl ""{code:GetFastaggUrl}"" -DatabaseUrl ""{code:GetDatabaseUrl}"" -QdrantUrl ""{code:GetQdrantUrl}"" -UiPort {code:GetUiPort} -ComposeProjectName ""{code:GetComposeProject}"" {code:GetFirewallSwitch} {code:GetSilentSwitch}"; \
  WorkingDir: "{app}\app"; Flags: waituntilterminated; StatusMsg: "Проверка системы / Docker / образы / smoke…"
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\app\packaging\Register-Autostart.ps1"" -InstallRoot ""{app}"""; \
  WorkingDir: "{app}\app"; Flags: runasoriginaluser waituntilterminated; Tasks: autostart; StatusMsg: "Автозапуск для текущего пользователя…"
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File ""{app}\app\scripts\windows\Open-Rag.ps1"" -InstallRoot ""{app}"""; \
  Description: "Открыть RAG в браузере"; Flags: nowait postinstall skipifsilent

[Code]
var
  DataPage: TInputDirWizardPage;
  InboxPage: TInputDirWizardPage;
  OptsPage: TInputQueryWizardPage;
  DbPage: TInputQueryWizardPage;
  DataRootValue, InboxValue, FastaggValue, DbUrlValue, QdrantUrlValue, UiPortValue, ComposeProjectValue: String;
  UseExternalDb, UseExternalQdrant: Boolean;

function GetDataRoot(Param: String): String;
begin
  if DataRootValue <> '' then Result := DataRootValue else Result := ExpandConstant('{app}');
end;

function GetInboxDir(Param: String): String;
begin
  if InboxValue <> '' then Result := InboxValue else Result := ExpandConstant('{app}') + '\inbox';
end;

function GetFastaggUrl(Param: String): String;
begin
  Result := FastaggValue;
end;

function GetDatabaseUrl(Param: String): String;
begin
  if UseExternalDb then Result := DbUrlValue else Result := '';
end;

function GetQdrantUrl(Param: String): String;
begin
  if UseExternalQdrant then Result := QdrantUrlValue else Result := '';
end;

function GetUiPort(Param: String): String;
begin
  if UiPortValue <> '' then Result := UiPortValue else Result := '28080';
end;

function GetComposeProject(Param: String): String;
begin
  if ComposeProjectValue <> '' then Result := ComposeProjectValue else Result := 'rag5060';
end;

function GetFirewallSwitch(Param: String): String;
begin
  if WizardIsTaskSelected('firewalllan') then Result := '-OpenFirewallLan' else Result := '';
end;

function GetSilentSwitch(Param: String): String;
begin
  if WizardSilent then
    Result := '-Silent -SkipPrereqGui'
  else
    Result := '';
end;

function InitializeSetup(): Boolean;
var
  LogPath: String;
begin
  { PrivilegesRequired=admin normally elevates before this; keep a clear fail + log if not. }
  Result := True;
  if not IsAdminInstallMode then
  begin
    LogPath := ExpandConstant('{src}\RAG5060-setup-needs-admin.log');
    SaveStringToFile(LogPath,
      'RAG5060 Setup requires administrator rights (UAC). Re-run the installer and accept the elevation prompt. Exit without elevated rights.' + #13#10,
      False);
    MsgBox('Для установки RAG5060 нужны права администратора. Примите запрос UAC и повторите запуск.', mbError, MB_OK);
    Result := False;
  end;
end;

function LoadPreviousSettings: Boolean;
var
  PrevDir, PrevPort, PrevData, PrevProject: String;
begin
  Result := False;
  if RegQueryStringValue(HKLM, 'Software\RAG5060', 'InstallDir', PrevDir) then
  begin
    Result := True;
    if RegQueryStringValue(HKLM, 'Software\RAG5060', 'UiPort', PrevPort) and (PrevPort <> '') then
      UiPortValue := PrevPort;
    if RegQueryStringValue(HKLM, 'Software\RAG5060', 'DataRoot', PrevData) and (PrevData <> '') then
      DataRootValue := PrevData;
    if RegQueryStringValue(HKLM, 'Software\RAG5060', 'ComposeProjectName', PrevProject) and (PrevProject <> '') then
      ComposeProjectValue := PrevProject;
  end;
end;

procedure InitializeWizard;
var
  ParamPort, ParamProject: String;
begin
  LoadPreviousSettings;
  { Silent/CLI: Setup.exe /UIPORT=28081 /COMPOSEPROJECT=rag5060test }
  ParamPort := ExpandConstant('{param:UIPORT|}');
  if ParamPort <> '' then UiPortValue := ParamPort;
  ParamProject := ExpandConstant('{param:COMPOSEPROJECT|}');
  if ParamProject <> '' then ComposeProjectValue := ParamProject;

  DataPage := CreateInputDirPage(wpSelectDir,
    'Папка данных', 'Где хранить postgres / qdrant / backups (можно другой диск)',
    'Выберите корень данных (по умолчанию = папка установки):', False, '');
  DataPage.Add('');
  { Do not ExpandConstant app here — not initialized yet }
  if DataRootValue <> '' then
    DataPage.Values[0] := DataRootValue
  else
    DataPage.Values[0] := 'D:\RAG5060';

  InboxPage := CreateInputDirPage(DataPage.ID,
    'Папка inbox', 'Куда класть документы для автозагрузки',
    'Выберите папку inbox:', False, '');
  InboxPage.Add('');
  InboxPage.Values[0] := 'D:\RAG5060' + '\inbox';

  OptsPage := CreateInputQueryPage(InboxPage.ID,
    'Fastagg, порт UI, compose project', 'Агрегатор / порт / имя проекта Docker',
    'Оставьте fastagg пустым для автопоиска. Compose project отделяет тестовый стек от боевого.');
  OptsPage.Add('URL fastagg (пусто = авто):', False);
  OptsPage.Add('Порт UI:', False);
  OptsPage.Add('COMPOSE_PROJECT_NAME:', False);
  OptsPage.Values[0] := '';
  if UiPortValue <> '' then
    OptsPage.Values[1] := UiPortValue
  else
    OptsPage.Values[1] := '28080';
  if ComposeProjectValue <> '' then
    OptsPage.Values[2] := ComposeProjectValue
  else
    OptsPage.Values[2] := 'rag5060';

  DbPage := CreateInputQueryPage(OptsPage.ID,
    'База данных и Qdrant', 'Встроенные сервисы или внешние URL',
    'Для внешней БД укажите DATABASE_URL; иначе оставьте пустым (встроенный postgres).' + #13#10 +
    'Для внешнего Qdrant укажите QDRANT_URL; иначе пусто.');
  DbPage.Add('DATABASE_URL (пусто = встроенная БД):', False);
  DbPage.Add('QDRANT_URL (пусто = встроенный):', False);
  DbPage.Values[0] := '';
  DbPage.Values[1] := '';
end;

procedure CurPageChanged(CurPageID: Integer);
begin
  if CurPageID = DataPage.ID then
  begin
    if (DataRootValue = '') or (Pos('RAG5060', DataPage.Values[0]) > 0) then
      DataPage.Values[0] := WizardDirValue;
  end;
  if CurPageID = InboxPage.ID then
  begin
    if InboxValue = '' then
      InboxPage.Values[0] := WizardDirValue + '\inbox';
  end;
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    if DataPage.Values[0] = 'D:\RAG5060' then
      DataPage.Values[0] := WizardDirValue;
    if InboxPage.Values[0] = ('D:\RAG5060' + '\inbox') then
      InboxPage.Values[0] := WizardDirValue + '\inbox';
  end;
  if CurPageID = DataPage.ID then
  begin
    if Trim(DataPage.Values[0]) = '' then
    begin
      MsgBox('Укажите папку данных.', mbError, MB_OK);
      Result := False;
    end
    else
      DataRootValue := Trim(DataPage.Values[0]);
  end;
  if CurPageID = InboxPage.ID then
  begin
    if Trim(InboxPage.Values[0]) = '' then
    begin
      MsgBox('Укажите папку inbox.', mbError, MB_OK);
      Result := False;
    end
    else
      InboxValue := Trim(InboxPage.Values[0]);
  end;
  if CurPageID = OptsPage.ID then
  begin
    FastaggValue := Trim(OptsPage.Values[0]);
    UiPortValue := Trim(OptsPage.Values[1]);
    ComposeProjectValue := Trim(OptsPage.Values[2]);
    if UiPortValue = '' then UiPortValue := '28080';
    if ComposeProjectValue = '' then ComposeProjectValue := 'rag5060';
  end;
  if CurPageID = DbPage.ID then
  begin
    DbUrlValue := Trim(DbPage.Values[0]);
    QdrantUrlValue := Trim(DbPage.Values[1]);
    UseExternalDb := DbUrlValue <> '';
    UseExternalQdrant := QdrantUrlValue <> '';
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssInstall then
  begin
    if DataRootValue = '' then DataRootValue := ExpandConstant('{app}');
    if InboxValue = '' then InboxValue := ExpandConstant('{app}') + '\inbox';
    if UiPortValue = '' then UiPortValue := '28080';
    if ComposeProjectValue = '' then ComposeProjectValue := 'rag5060';
    ForceDirectories(DataRootValue + '\data\postgres');
    ForceDirectories(DataRootValue + '\data\qdrant');
    ForceDirectories(DataRootValue + '\data\valkey');
    ForceDirectories(DataRootValue + '\data\rag');
    ForceDirectories(InboxValue + '\processed');
    ForceDirectories(InboxValue + '\failed');
    ForceDirectories(DataRootValue + '\config');
    ForceDirectories(DataRootValue + '\offline');
    ForceDirectories(DataRootValue + '\backups');
    ForceDirectories(DataRootValue + '\logs');
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Root: String;
  ResultCode: Integer;
begin
  if CurUninstallStep = usUninstall then
  begin
    { Stop stack quietly; never remove data unless task selected later }
    Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + ExpandConstant('{app}\app\scripts\windows\Stop-Rag.ps1') + '" -InstallRoot "' + ExpandConstant('{app}') + '"',
      '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    try
      Exec('schtasks.exe', '/Delete /TN "RAG5060-UpdateWatch" /F', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
    except
    end;
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    if not WizardIsTaskSelected('removedata') then
      exit;
    Root := ExpandConstant('{app}');
    if MsgBox('Удалить data\, inbox\, backups\ в ' + Root + '?', mbConfirmation, MB_YESNO) = IDYES then
    begin
      DelTree(Root + '\data', True, True, True);
      DelTree(Root + '\inbox', True, True, True);
      DelTree(Root + '\backups', True, True, True);
      DelTree(Root + '\config', True, True, True);
      DelTree(Root + '\logs', True, True, True);
    end;
  end;
end;
