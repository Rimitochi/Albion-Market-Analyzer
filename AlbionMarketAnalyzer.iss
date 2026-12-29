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
CloseApplications=yes
RestartApplications=no
[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"
[Messages]
WelcomeLabel2=O AMA baixa atualizações do GitHub e as instala ao fechar o programa. Você pode desativar essa opção na aba Atualizações.%n%nClique em Avançar para continuar.
[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; GroupDescription: "Atalhos:"; Flags: checkedonce
[Files]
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
