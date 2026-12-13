# Rastreo de licitaciones de Navaxis en un ordenador con Windows.
# Lo lanza el Programador de tareas. Uso:
#   ejecutar.ps1                 rastreo normal
#   ejecutar.ps1 -Modo SiFalta   solo si hoy no ha salido bien (repesca)
#   ejecutar.ps1 -Modo SiLoPiden solo si en GitHub se ha cambiado .github/lanzar-rastreo.txt
param([string]$Modo = "")

$ErrorActionPreference = "Continue"
$Repo    = Join-Path $env:USERPROFILE "rastreador-licitaciones-navaxis"
$Conf    = Join-Path $env:APPDATA "rastreador-navaxis"
$Token   = Join-Path $Conf "token"
$OkFile  = Join-Path $Conf "ultimo-ok"
$Lanzar  = Join-Path $Conf "ultimo-lanzar"
$Bloqueo = Join-Path $Conf "en-marcha"
$Log     = Join-Path $Conf "rastreador.log"
$PyFile  = Join-Path $Conf "python.txt"
$Hoy     = Get-Date -Format "yyyy-MM-dd"
$env:PYTHONUTF8 = "1"
# Leer en UTF-8 lo que escribe Python, para que los acentos salgan bien en el registro
try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}
$OutputEncoding = [Text.Encoding]::UTF8
$env:GIT_TERMINAL_PROMPT = "0"

function Log($t) { "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $t | Out-File -FilePath $Log -Append -Encoding utf8 }

if (-not (Test-Path $Token)) { Log "Falta el permiso de GitHub. Vuelve a ejecutar el instalador."; exit 1 }
$tok  = (Get-Content $Token -Raw).Trim()
$auth = [Convert]::ToBase64String([Text.Encoding]::ASCII.GetBytes("x-access-token:$tok"))
function GitAuth { git -c credential.helper= -c "http.extraHeader=Authorization: Basic $auth" @args 2>&1 | ForEach-Object { Log $_ } ; return $LASTEXITCODE }

Set-Location $Repo

if ($Modo -eq "SiFalta" -and (Test-Path $OkFile) -and ((Get-Content $OkFile -Raw).Trim() -eq $Hoy)) { exit 0 }

if ($Modo -eq "SiLoPiden") {
  git -c credential.helper= -c "http.extraHeader=Authorization: Basic $auth" fetch -q origin main 2>$null
  $marca = git rev-parse "origin/main:.github/lanzar-rastreo.txt" 2>$null
  if (-not $marca) { exit 0 }
  if (-not (Test-Path $Lanzar)) { Set-Content $Lanzar $marca; exit 0 }
  if ($marca -eq (Get-Content $Lanzar -Raw).Trim()) { exit 0 }
  Set-Content $Lanzar $marca
  Log "Rastreo pedido desde GitHub"
}

# Evitar dos rastreos a la vez
try { $cerrojo = [IO.File]::Open($Bloqueo, 'OpenOrCreate', 'ReadWrite', 'None') }
catch { Log "Ya hay un rastreo en marcha; se omite este."; exit 0 }

try {
  Log "Inicio del rastreo"
  if ((GitAuth pull -q --rebase -X theirs origin main) -ne 0) { Log "Aviso: no se pudo actualizar el repositorio" }

  $py = (Get-Content $PyFile -Raw).Trim()
  & $py rastreador.py 2>&1 | ForEach-Object { Log $_ }
  $codigo = $LASTEXITCODE

  git add -A datos pliegos NOVEDADES.md 2>$null
  git diff --cached --quiet
  if ($LASTEXITCODE -ne 0) {
    git commit -q -m "Rastreo $Hoy (Windows)" | Out-Null
    foreach ($i in 1..3) {
      if ((GitAuth pull -q --rebase -X theirs origin main) -eq 0 -and (GitAuth push -q origin HEAD:main) -eq 0) { break }
      Log "Fallo al subir a GitHub (intento $i); reintentando"
      Start-Sleep -Seconds 30
    }
  }

  $errores = Select-String -Path (Join-Path $Repo "NOVEDADES.md") -Pattern "Fuentes con error" -Quiet
  if ($codigo -eq 0 -and -not $errores) { Set-Content $OkFile $Hoy; Log "Rastreo correcto" }
  else { Log "Rastreo con errores (ver NOVEDADES.md)" }
}
finally { $cerrojo.Close() }
