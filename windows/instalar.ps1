# Instalador del rastreador de licitaciones de Navaxis en Windows.
# Uso: abrir PowerShell (no hace falta como administrador) y pegar:
#   powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://raw.githubusercontent.com/julianmateoslambertos-star/rastreador-licitaciones-navaxis/main/windows/instalar.ps1 | iex"

$ErrorActionPreference = "Stop"
$RepoUrl = "https://github.com/julianmateoslambertos-star/rastreador-licitaciones-navaxis.git"
$Repo    = Join-Path $env:USERPROFILE "rastreador-licitaciones-navaxis"
$Conf    = Join-Path $env:APPDATA "rastreador-navaxis"
$Token   = Join-Path $Conf "token"

function Paso($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }
function RecargarPath { $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User") }

Write-Host "=== Instalación del rastreador de licitaciones de Navaxis ===" -ForegroundColor Green

# 1. Git y Python
Paso "Comprobando Git y Python"
if (-not (Get-Command git -ErrorAction SilentlyContinue)) {
  Write-Host "Instalando Git (puede pedir permiso a Windows)..."
  winget install --id Git.Git -e --silent --accept-source-agreements --accept-package-agreements | Out-Null
  RecargarPath
}
# Buscar Python sin que un error corte el instalador (con "Stop", Windows PowerShell 5.1
# convierte en error fatal lo que escribe el acceso directo de la Microsoft Store)
function BuscarPython {
  $ErrorActionPreference = "Continue"
  $r = $null
  if (Get-Command py -ErrorAction SilentlyContinue) {
    try { $r = (& py -3 -c "import sys;print(sys.executable)" 2>$null) } catch { $r = $null }
  }
  if (-not $r) {
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd -and $cmd.Source -notlike "*WindowsApps*") {   # el acceso directo de la Microsoft Store no es Python de verdad
      try { $r = (& python -c "import sys;print(sys.executable)" 2>$null) } catch { $r = $null }
    }
  }
  if ($r -like "*WindowsApps*") { $r = $null }
  return $r
}
$py = BuscarPython
if (-not $py) {
  Write-Host "Instalando Python 3.12 (puede pedir permiso a Windows)..."
  winget install --id Python.Python.3.12 -e --silent --accept-source-agreements --accept-package-agreements | Out-Null
  RecargarPath
  $py = BuscarPython
}
if (-not (Get-Command git -ErrorAction SilentlyContinue) -or -not $py) {
  Write-Host "No se han podido instalar Git o Python. Cierra PowerShell, ábrelo de nuevo y vuelve a pegar el comando." -ForegroundColor Red
  return
}
Write-Host "Python: $py"
# Windows no trae la base de datos de zonas horarias que usa Python
& $py -m pip install --quiet --user --disable-pip-version-check tzdata

# 2. Permiso de GitHub (se guarda solo en este usuario de Windows)
Paso "Permiso de GitHub"
New-Item -ItemType Directory -Force -Path $Conf | Out-Null
icacls $Conf /inheritance:r /grant:r "${env:USERNAME}:(OI)(CI)F" | Out-Null
Set-Content -Path (Join-Path $Conf "python.txt") -Value $py
if (-not (Test-Path $Token)) {
  $seguro = Read-Host "Pega el permiso de GitHub (empieza por github_pat_) y pulsa Intro" -AsSecureString
  $tok = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($seguro)).Trim()
  if ($tok -notlike "github_pat_*" -and $tok -notlike "ghp_*") { Write-Host "Eso no parece un permiso de GitHub. Vuelve a pegar el comando." -ForegroundColor Red; return }
  Set-Content -Path $Token -Value $tok -NoNewline
}
$tok  = (Get-Content $Token -Raw).Trim()
$auth = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("x-access-token:$tok"))

# 3. Copia del repositorio
Paso "Descargando el rastreador"
$ErrorActionPreference = "Continue"
if (Test-Path (Join-Path $Repo ".git")) {
  git -C $Repo -c credential.helper= -c "http.extraHeader=Authorization: Basic $auth" pull -q --rebase origin main
} else {
  git -c credential.helper= -c "http.extraHeader=Authorization: Basic $auth" clone -q $RepoUrl $Repo
}
git -C $Repo config user.name "rastreador-navaxis (Windows)"
git -C $Repo config user.email "julianmateoslambertos-star@users.noreply.github.com"
git -C $Repo -c credential.helper= -c "http.extraHeader=Authorization: Basic $auth" push -q --dry-run origin HEAD:main 2>$null
if ($LASTEXITCODE -ne 0) {
  Write-Host "El permiso de GitHub no deja subir cambios. Revisa que tenga Contents: Read and write y vuelve a pegar el comando." -ForegroundColor Red
  Remove-Item $Token -Force
  return
}

# 4. Tareas programadas
Paso "Programando el rastreo"
$vbs = Join-Path $Repo "windows\oculto.vbs"
$ajustes = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 4)
$dias = "Monday","Tuesday","Wednesday","Thursday","Friday"

Register-ScheduledTask -Force -TaskName "Navaxis - Rastreo de licitaciones" `
  -Description "Rastreo diario de licitaciones de Navaxis (si el ordenador estaba apagado o dormido, se hace al encenderlo)." `
  -Action (New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$vbs`"") `
  -Trigger (New-ScheduledTaskTrigger -Weekly -DaysOfWeek $dias -At "06:20") -Settings $ajustes | Out-Null

Register-ScheduledTask -Force -TaskName "Navaxis - Repesca del rastreo" `
  -Description "Repite el rastreo a las 7:05 si el de las 6:20 no salió bien." `
  -Action (New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$vbs`" SiFalta") `
  -Trigger (New-ScheduledTaskTrigger -Weekly -DaysOfWeek $dias -At "07:05") -Settings $ajustes | Out-Null

$cada15 = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) -RepetitionInterval (New-TimeSpan -Minutes 15) -RepetitionDuration (New-TimeSpan -Days 3650)
$ajustes15 = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 4)
Register-ScheduledTask -Force -TaskName "Navaxis - Rastreo pedido desde GitHub" `
  -Description "Cada 15 minutos mira si se ha pedido un rastreo desde GitHub." `
  -Action (New-ScheduledTaskAction -Execute "wscript.exe" -Argument "`"$vbs`" SiLoPiden") `
  -Trigger $cada15 -Settings $ajustes15 | Out-Null

# 5. Primer rastreo
Paso "Lanzando el primer rastreo (revisa los últimos 30 días; puede tardar un rato)"
Start-ScheduledTask -TaskName "Navaxis - Rastreo de licitaciones"
Write-Host ""
Write-Host "Instalado. Rastreo de lunes a viernes a las 6:20 (repesca a las 7:05)." -ForegroundColor Green
Write-Host "Si el ordenador está apagado o dormido a esa hora, se hace al encenderlo."
Write-Host "Registro: $(Join-Path $Conf 'rastreador.log')"
Write-Host "Ya puedes cerrar esta ventana."
