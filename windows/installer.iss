; Installs ELRS USB and, if it isn't there yet, the vJoy virtual joystick driver.
; Build: ISCC /DVersion=1.2.3 windows\installer.iss  (needs dist\ELRS-USB.exe and vJoySetup.exe)

[Setup]
AppId={{6B0B6E0B-0C1B-4B52-9E0C-5D9E3A0F6C11}
AppName=ELRS USB
AppVersion={#Version}
AppPublisher=bolagnaise
AppPublisherURL=https://github.com/bolagnaise/elrs-usb
DefaultDirName={autopf}\ELRS USB
DefaultGroupName=ELRS USB
DisableProgramGroupPage=yes
PrivilegesRequired=admin
MinVersion=10.0.14393
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
SourceDir=..
OutputDir=.
OutputBaseFilename=ELRS-USB-Windows-Setup
WizardStyle=modern
SetupIconFile=icon\icon.ico
UninstallDisplayIcon={app}\ELRS-USB.exe

[Tasks]
Name: vjoy; Description: "Install the vJoy driver, so games see your drone as a controller"; Check: not VJoyInstalled
Name: desktopicon; Description: "Create a desktop shortcut"

[Files]
Source: "dist\ELRS-USB.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "windows\vJoy-LICENSE.txt"; DestDir: "{app}"
Source: "vJoySetup.exe"; DestDir: "{tmp}"; Flags: deleteafterinstall; Tasks: vjoy

[Icons]
Name: "{group}\ELRS USB"; Filename: "{app}\ELRS-USB.exe"
Name: "{autodesktop}\ELRS USB"; Filename: "{app}\ELRS-USB.exe"; Tasks: desktopicon

[Run]
Filename: "{tmp}\vJoySetup.exe"; Parameters: "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /SP-"; StatusMsg: "Installing the vJoy driver. This can take a few minutes..."; Tasks: vjoy; AfterInstall: CheckVJoy
Filename: "{app}\ELRS-USB.exe"; Description: "Open ELRS USB"; Flags: postinstall nowait skipifsilent

[Code]
function VJoyInstalled: Boolean;
begin
  Result := FileExists(ExpandConstant('{commonpf64}\vJoy\x64\vJoyInterface.dll'));
end;

procedure CheckVJoy;
begin
  if not VJoyInstalled then
    SuppressibleMsgBox('The vJoy driver could not be installed. ELRS USB still works, but games will not see your drone as a controller. Restart the PC and run this installer again.', mbError, MB_OK, IDOK);
end;
