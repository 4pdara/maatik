# Installs the built setup file as a person would get it, and checks what the taskbar depends on:
# the shortcut's target and identity, and that the app opens a window. Run by build-desktop only
# (it installs and removes Maatik on the machine it runs on).
param([Parameter(Mandatory)][string]$Setup)
$ErrorActionPreference = 'Stop'
$conf = Get-Content "$PSScriptRoot/../src-tauri/tauri.conf.json" -Raw -Encoding utf8 | ConvertFrom-Json
$exe = "$env:LOCALAPPDATA\Maatik\Maatik.exe"
$menu = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs"
$bad = @()

Start-Process $Setup -ArgumentList '/S' -Wait
if (-not (Test-Path $exe)) { throw "not installed: $exe" }

$folder = (New-Object -ComObject Shell.Application).Namespace($menu)
$link = $folder.ParseName('Maatik.lnk')
if (-not $link) { throw 'no shortcut in the Start menu' }
$id = $link.ExtendedProperty('System.AppUserModel.ID')
$target = (New-Object -ComObject WScript.Shell).CreateShortcut("$menu\Maatik.lnk").TargetPath
"shortcut: $target, identity: $id"
if ($target -ne $exe) { $bad += "the shortcut opens $target" }
if ($id -ne $conf.identifier) { $bad += "the shortcut's identity is '$id', not '$($conf.identifier)'" }

Start-Process "$menu\Maatik.lnk"
$app = $null
foreach ($i in 1..30) {
  Start-Sleep 1
  $app = Get-Process Maatik -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | Select-Object -First 1
  if ($app) { break }
}
if ($app) { "window open: $($app.MainWindowTitle), version $($app.FileVersion)"; Stop-Process -Id $app.Id } else { $bad += 'no window opened' }

Start-Sleep 2
Start-Process "$env:LOCALAPPDATA\Maatik\uninstall.exe" -ArgumentList '/S' -Wait
foreach ($i in 1..20) { if (-not (Test-Path $exe)) { break }; Start-Sleep 1 }
if (Test-Path $exe) { $bad += 'the uninstaller left Maatik.exe' }
if (Test-Path "$menu\Maatik.lnk") { $bad += 'the uninstaller left the shortcut' }
if ($bad) { throw ($bad -join '; ') }
'installed, opened and removed: ok'
