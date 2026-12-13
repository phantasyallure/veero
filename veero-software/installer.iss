; Optional: turns dist\Veero into a single "Veero-Setup.exe" with Start-menu + desktop shortcuts.
; Install Inno Setup (free, jrsoftware.org), open this file, press Compile. Run build.bat first.
[Setup]
AppName=Veero
AppVersion=2.0
AppPublisher=Veero Solutions
DefaultDirName={autopf}\Veero
DefaultGroupName=Veero
OutputBaseFilename=Veero-Setup
OutputDir=installer
SetupIconFile=assets\veero.ico
UninstallDisplayIcon={app}\Veero.exe
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest

[Files]
Source: "dist\Veero\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Veero"; Filename: "{app}\Veero.exe"
Name: "{autodesktop}\Veero"; Filename: "{app}\Veero.exe"

[Run]
Filename: "{app}\Veero.exe"; Description: "Open Veero"; Flags: nowait postinstall skipifsilent
