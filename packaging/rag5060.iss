; RAG5060 Windows Setup — Inno Setup 6 (как fastagg.iss, без PyInstaller).
; Сборка: ISCC /DMyAppVersion=… /DMyAppVersionFull=… /DMyAppVersionQuad=… packaging\rag5060.iss
; Перед ISCC: packaging\stage-app.ps1 → dist\stage\app

#define MyAppName "RAG5060"
#ifndef MyAppVersion
  #define MyAppVersion "0.2.0"
#endif
#ifndef MyAppVersionFull
  #define MyAppVersionFull "0.2.0"
#endif
#ifndef MyAppVersionQuad
  #define MyAppVersionQuad "0.2.0.0"
#endif
#ifndef SetupBaseName
  #define SetupBaseName "RAG5060-Setup-0.2.0"
#endif

[Setup]
; Постоянный AppId — апгрейд поверх той же установки
AppId={{B7E2A91F-4C38-4D6A-9E1B-8F0C2A5D7E33}}
AppName={#MyAppName}
AppVersion={#MyAppVersionFull}
VersionInfoVersion={#MyAppVersionQuad}
AppPublisher=RAG5060
DefaultDirName=D:\RAG5060
DefaultGroupName=RAG5060
DisableProgramGroupPage=yes
OutputDir=..\dist\installer
OutputBaseFilename={#SetupBaseName}
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin
WizardStyle=modern
UninstallDisplayName=RAG5060
InfoBeforeFile=README-SMARTSCREEN.txt

[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "autostart"; Description: "Автозапуск RAG при входе (после fastagg)"; GroupDescription: "Дополнительно:"; Flags: unchecked
Name: "desktopicon"; Description: "Ярлыки на рабочем столе"; GroupDescription: "Дополнительно:"; Flags: checkedonce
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
; Код/compose в app\ — обновляется при апгрейде
Source: "..\dist\stage\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs
; Пустые маркеры данных — не удалять при uninstall без галочки (см. [Code])
Source: "data-keep.txt"; DestDir: "{app}\data"; Flags: ignoreversion uninsneveruninstall
Source: "data-keep.txt"; DestDir: "{app}\inbox"; Flags: ignoreversion uninsneveruninstall
Source: "data-keep.txt"; DestDir: "{app}\backups"; Flags: ignoreversion uninsneveruninstall
Source: "data-keep.txt"; DestDir: "{app}\config"; Flags: ignoreversion uninsneveruninstall

[Icons]
Name: "{group}\RAG5060 — Запуск"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\app\scripts\start.ps1"" -RagPath ""{app}\app"""; WorkingDir: "{app}\app"
Name: "{group}\RAG5060 — Стоп"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -Command ""Set-Location '{app}\app'; docker compose -f docker-compose.yml -f docker-compose.fastagg.yml -f docker-compose.bind.yml stop"""; WorkingDir: "{app}\app"
Name: "{group}\RAG5060 — Открыть inbox"; Filename: "{win}\explorer.exe"; Parameters: """{code:GetInboxDir}"""
Name: "{group}\RAG5060 — Doctor"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\app\scripts\doctor.ps1"" -RagPath ""{app}\app"""; WorkingDir: "{app}\app"
Name: "{group}\RAG5060 — Обновить"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\app\scripts\update.ps1"" -InstallRoot ""{app}"""; WorkingDir: "{app}\app"
Name: "{group}\Удалить RAG5060"; Filename: "{uninstallexe}"
Name: "{autodesktop}\RAG5060 — Запуск"; Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\app\scripts\start.ps1"" -RagPath ""{app}\app"""; Tasks: desktopicon
Name: "{autodesktop}\RAG5060 — inbox"; Filename: "{win}\explorer.exe"; Parameters: """{code:GetInboxDir}"""; Tasks: desktopicon

[Registry]
Root: HKLM; Subkey: "Software\RAG5060"; ValueType: string; ValueName: "InstallDir"; ValueData: "{app}"; Flags: uninsdeletekey
Root: HKLM; Subkey: "Software\RAG5060"; ValueType: string; ValueName: "AppPath"; ValueData: "{app}\app"
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "RAG5060"; ValueData: "powershell.exe -NoProfile -ExecutionPolicy Bypass -File ""{app}\app\scripts\start.ps1"" -RagPath ""{app}\app"""; Tasks: autostart; Flags: uninsdeletevalue

[Run]
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; \
  Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\app\packaging\install-from-setup.ps1"" -InstallRoot ""{app}"" -DataRoot ""{code:GetDataRoot}"" -InboxPath ""{code:GetInboxDir}"" -FastaggUrl ""{code:GetFastaggUrl}"" -DatabaseUrl ""{code:GetDatabaseUrl}"" -QdrantUrl ""{code:GetQdrantUrl}"" -UiPort {code:GetUiPort} {code:GetFirewallSwitch}"; \
  WorkingDir: "{app}\app"; Flags: waituntilterminated; StatusMsg: "Настройка Docker / compose / smoke…"
Filename: "{sys}\cmd.exe"; Parameters: "/C start http://127.0.0.1:{code:GetUiPort}/"; Description: "Открыть RAG в браузере"; Flags: nowait postinstall skipifsilent

[Code]
var
  DataPage: TInputDirWizardPage;
  InboxPage: TInputDirWizardPage;
  OptsPage: TInputQueryWizardPage;
  DbPage: TInputQueryWizardPage;
  DataRootValue, InboxValue, FastaggValue, DbUrlValue, QdrantUrlValue, UiPortValue: String;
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

function GetFirewallSwitch(Param: String): String;
begin
  if WizardIsTaskSelected('firewalllan') then Result := '-OpenFirewallLan' else Result := '';
end;

procedure InitializeWizard;
begin
  DataPage := CreateInputDirPage(wpSelectDir,
    'Папка данных', 'Где хранить postgres / qdrant / backups (можно другой диск)',
    'Выберите корень данных (по умолчанию = папка установки):', False, '');
  DataPage.Add('');
  DataPage.Values[0] := ExpandConstant('{app}');

  InboxPage := CreateInputDirPage(DataPage.ID,
    'Папка inbox', 'Куда класть документы для автозагрузки',
    'Выберите папку inbox:', False, '');
  InboxPage.Add('');
  InboxPage.Values[0] := ExpandConstant('{app}') + '\inbox';

  OptsPage := CreateInputQueryPage(InboxPage.ID,
    'Fastagg и порт UI', 'Адрес агрегатора и порт веб-интерфейса',
    'Оставьте fastagg пустым для автопоиска (localhost / host.docker.internal / LAN).');
  OptsPage.Add('URL fastagg (пусто = авто):', False);
  OptsPage.Add('Порт UI:', False);
  OptsPage.Values[0] := '';
  OptsPage.Values[1] := '28080';

  DbPage := CreateInputQueryPage(OptsPage.ID,
    'База данных и Qdrant', 'Встроенные сервисы или внешние URL',
    'Для внешней БД укажите DATABASE_URL; иначе оставьте пустым (встроенный postgres).' + #13#10 +
    'Для внешнего Qdrant укажите QDRANT_URL; иначе пусто.');
  DbPage.Add('DATABASE_URL (пусто = встроенная БД):', False);
  DbPage.Add('QDRANT_URL (пусто = встроенный):', False);
  DbPage.Values[0] := '';
  DbPage.Values[1] := '';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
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
    if UiPortValue = '' then UiPortValue := '28080';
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
begin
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
