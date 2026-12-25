; Script de instalador para Windows — Inno Setup 6+
; Compilar con: iscc installer\QuickShortcut.iss

#define MyAppName "QuickShortcut"
#define MyAppVersion "1.2.0"
#define MyAppPublisher "QuickShortcut"
#define MyAppURL "https://tudominio.com"
#define MyAppExeName "QuickShortcut.exe"

[Setup]
AppId={{8D6B5E2A-4C93-4F21-9A3E-71B6E24C8810}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
AppMutex=Local\QuickShortcut_SingleInstance_Mutex
CloseApplications=yes
DefaultDirName={commonpf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile=..\LICENSE.txt
InfoBeforeFile=..\DISCLAIMER.md
PrivilegesRequired=admin
UsedUserAreasWarning=no
ShowLanguageDialog=no
OutputDir=..\dist\installer
OutputBaseFilename=QuickShortcut-Setup-{#MyAppVersion}
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "startup"; Description: "Iniciar {#MyAppName} automáticamente con Windows"; GroupDescription: "Opciones de inicio:"; Flags: unchecked

[Files]
Source: "..\dist\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\THIRD_PARTY_LICENSES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\PRIVACY_POLICY.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\DISCLAIMER.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Desinstalar {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
; Entrada opcional de inicio automatico al instalar
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "QuickShortcut"; ValueData: """{app}\{#MyAppExeName}"""; Flags: uninsdeletevalue; Tasks: startup
; Garantiza eliminar la entrada Run al desinstalar incluso si el usuario la activo desde la app
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "QuickShortcut"; Flags: uninsdeletevalue

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; Cerrar cualquier instancia activa antes de limpiar archivos y configuracion
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM {#MyAppExeName}"; Flags: runhidden; RunOnceId: "KillQuickShortcut"
; Eliminar la tarea programada de inicio elevado si el usuario activo Siempre Admin + Inicio automatico
Filename: "{sys}\schtasks.exe"; Parameters: "/Delete /TN ""QuickShortcut"" /F"; Flags: runhidden; RunOnceId: "DeleteQuickShortcutTask"

[UninstallDelete]
; Borrar todo rastro de la aplicacion: carpeta de instalacion, configuracion, logs y datos locales
Type: filesandordirs; Name: "{app}"
Type: filesandordirs; Name: "{userappdata}\QuickShortcut"
Type: filesandordirs; Name: "{localappdata}\QuickShortcut"
Type: filesandordirs; Name: "{localappdata}\Programs\QuickShortcut"
