#define AppName "Albion Market Analyzer"
#include "ama_build_version.iss"
#define AppExe "AlbionMarketAnalyzer.exe"
[Setup]
AppId={{A8F5E897-2013-4C41-8C67-8C3120D8C2AC}
AppName={#AppName}
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersionNumber}
VersionInfoDescription=Albion Market Analyzer - {#AppVersion}
DefaultDirName={localappdata}\Programs\Albion Market Analyzer
DefaultGroupName=Albion Market Analyzer
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=dist
OutputBaseFilename={#SetupBaseName}
SetupIconFile=AMA.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableWelcomePage=no
CloseApplications=no
RestartApplications=no
SetupMutex=Local\AlbionMarketAnalyzer_Setup_A8F5E897
[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
[Messages]
WelcomeLabel2=O AMA baixa atualizações do GitHub e as instala ao fechar o programa. Você pode desativar essa opção na aba Atualizações.%n%nClique em Avançar para continuar.
[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; GroupDescription: "Atalhos:"; Flags: checkedonce
[Files]
Source: "ama_close_processes.ps1"; Flags: dontcopy
Source: "dist\{#AppExe}"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; IconFilename: "{app}\{#AppExe}"
Name: "{userdesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; IconFilename: "{app}\{#AppExe}"; Tasks: desktopicon
[Run]
Filename: "{app}\{#AppExe}"; Description: "Abrir Albion Market Analyzer"; Flags: nowait postinstall skipifsilent; Check: not IsAMAUpdate
Filename: "https://npcap.com/#download"; Description: "Abrir site oficial do Npcap (necessário apenas se ainda não estiver instalado)"; Flags: shellexec nowait postinstall skipifsilent unchecked

Filename: "{app}\{#AppExe}"; Flags: nowait runasoriginaluser; Check: IsAMAUpdate

[Code]
function IsAMAUpdate: Boolean;
begin
  Result := ExpandConstant('{param:AMAUPDATE|0}') = '1';
end;

// Também atende clientes antigos, que iniciam o Setup antes de sair.
// $12 = fmOpenReadWrite or fmShareExclusive. Nunca cria nem trunca o EXE.
function AMAFileReady(const Target: String): Boolean;
var
  Probe: TFileStream;
begin
  Result := True;
  if not FileExists(Target) then Exit;
  try
    Probe := TFileStream.Create(Target, $12);
    Probe.Free;
  except
    Result := False;
  end;
end;

// The new installer also protects clients running any older AMA version.
function CloseAMAProcesses(const Target: String): Boolean;
var
  ExitCode: Integer;
  Script, Params: String;
begin
  Result := False;
  try
    Script := ExpandConstant('{tmp}\ama_close_processes.ps1');
    if not FileExists(Script) then ExtractTemporaryFile('ama_close_processes.ps1');
    Params := '-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
      Script + '" -Target "' + Target + '"';
    Log('AMA_CLOSE_BEGIN');
    if not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      Params, '', SW_HIDE, ewWaitUntilTerminated, ExitCode) then
    begin
      Log('AMA_CLOSE_EXEC_ERROR ' + IntToStr(ExitCode));
      Exit;
    end;
    Log('AMA_CLOSE_EXIT ' + IntToStr(ExitCode));
    Result := ExitCode = 0;
  except
    Log('AMA_CLOSE_ERROR');
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Target: String;
  Attempt: Integer;
begin
  Result := '';
  Target := ExpandConstant('{app}\{#AppExe}');
  if not FileExists(Target) then Exit;
  Log('AMA_WAIT_BEGIN ' + Target);
  if not CloseAMAProcesses(Target) then
  begin
    Result := 'Não foi possível encerrar com segurança os processos do AMA. ' +
      'Confira se você executou o AMA como administrador. Feche-o e tente novamente.';
    Exit;
  end;
  // A different file owner (e.g. a transient scanner) is not an AMA
  // process and must never be killed. Wait for that handle to be released.
  for Attempt := 1 to 240 do
  begin
    if AMAFileReady(Target) then
    begin
      Log('AMA_WAIT_END');
      Exit;
    end;
    Sleep(250);
  end;
  Log('AMA_WAIT_TIMEOUT');
  Result := 'As instâncias identificadas do AMA foram encerradas, mas o Windows ' +
    'ainda bloqueia o arquivo de instalação. Verifique as permissões ou reinicie o Windows e tente novamente.';
end;
