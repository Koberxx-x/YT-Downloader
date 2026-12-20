#define MyAppName "YT Downloader"
#define MyAppVersion "4.5.2"
#define MyAppPublisher "YT Downloader"
#define MyAppExeName "YTDownloader.exe"

[Setup]
AppId={{B1A2C3D4-E5F6-47A8-9012-3456789ABCDE}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppComments=Descargas de audio y vídeo en una sola aplicación.
SetupIconFile=assets\yt_downloader_icon.ico
WizardImageFile=assets\installer_wizard.bmp
WizardSmallImageFile=assets\installer_wizard_small.bmp
DefaultDirName={autopf}\YT Downloader
DefaultGroupName=YT Downloader
DisableProgramGroupPage=yes
OutputDir=installer_output
OutputBaseFilename=YTDownloader-Setup-{#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64
UninstallDisplayIcon={app}\{#MyAppExeName}
PrivilegesRequired=admin
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos adicionales:"

[Files]
Source: "dist\YTDownloader\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\YT Downloader"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\YT Downloader"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Iniciar YT Downloader"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
; User settings, queue, history and logs are intentionally stored in LocalAppData,
; not in {app}; uninstall therefore leaves them intact.
