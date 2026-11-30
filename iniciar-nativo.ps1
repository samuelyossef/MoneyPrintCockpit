# Inicia o MoneyPrinter Cockpit sem Docker: gateway, worker de geração, operador e MoneyPrinterTurbo.
# Uso: .\iniciar-nativo.ps1 [-MptDir C:\caminho\MoneyPrinterTurbo]   (clone da tag v1.3.7; padrão: runtime\MoneyPrinterTurbo)
# shortcut: sem supervisor, um processo que cai não reinicia; trocar pela casca Tauri na Fase 2.
param(
  [string]$MptDir = $(if ($env:MPT_DIR) { $env:MPT_DIR } else { Join-Path $PSScriptRoot 'runtime\MoneyPrinterTurbo' }),
  [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot
$runtime = Join-Path $repo 'runtime'

function Stop-WithMessage([string]$message) { Write-Host "ERRO: $message" -ForegroundColor Red; exit 1 }

# Pré-requisitos
$version = & $Python -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
if (-not $version -or [version]$version -lt [version]'3.11') { Stop-WithMessage "Python 3.11 ou mais novo não encontrado (comando '$Python')." }
$ffmpeg = (Get-Command ffmpeg -ErrorAction SilentlyContinue).Source
if (-not $ffmpeg) { Stop-WithMessage 'ffmpeg não está no PATH. Instale o FFmpeg e abra um novo terminal.' }
foreach ($file in 'moneyprinter\config.toml', 'secrets\mpt_api_key.txt', 'secrets\admin.json') {
  if (-not (Test-Path (Join-Path $runtime $file))) { Stop-WithMessage "runtime\$file não existe. Rode .\setup.ps1 -Native primeiro." }
}
if (-not $MptDir -or -not (Test-Path (Join-Path $MptDir 'main.py'))) {
  Stop-WithMessage 'Informe -MptDir com um clone do MoneyPrinterTurbo na tag v1.3.7 (git clone --branch v1.3.7 https://github.com/harry0703/MoneyPrinterTurbo.git).'
}
$MptDir = (Resolve-Path $MptDir).Path
$mptPython = Join-Path $MptDir '.venv\Scripts\python.exe'
if (-not (Test-Path $mptPython)) { $mptPython = $Python }

# Config do MPT a partir do gerado pelo setup.ps1, ajustado para rodar sem Redis e só no próprio PC.
$toml = Get-Content (Join-Path $runtime 'moneyprinter\config.toml') -Raw
$toml = $toml -replace '(?m)^enable_redis\s*=.*$', 'enable_redis = false' -replace '(?m)^listen_host\s*=.*$', 'listen_host = "127.0.0.1"'
$toml = $toml -replace '(?m)^ffmpeg_path\s*=.*\r?\n', ''
$toml = $toml -replace '(?m)^\[app\]\s*$', ("[app]`nffmpeg_path = '" + $ffmpeg + "'")
[IO.File]::WriteAllText((Join-Path $MptDir 'config.toml'), $toml, [Text.UTF8Encoding]::new($false))

$font = Join-Path $MptDir 'resource\fonts\Arial.ttf'
if (-not (Test-Path $font) -and (Test-Path 'C:\Windows\Fonts\arial.ttf')) { Copy-Item 'C:\Windows\Fonts\arial.ttf' $font }

# Mesmas variáveis que o compose.yaml passa aos containers.
$env:APP_DATA_DIR = $runtime
$env:TURBO_BASE_URL = 'http://127.0.0.1:8080'
$env:MPT_API_KEY_FILE = Join-Path $runtime 'secrets\mpt_api_key.txt'
$env:COCKPIT_ADMIN_FILE = Join-Path $runtime 'secrets\admin.json'
$env:COCKPIT_DISABLE_LOGIN = '1'
# O MPT só aceita material local dentro de storage\local_videos (resolvido com realpath; links de pasta não servem).
$env:CURATED_MATERIALS_DIR = Join-Path $MptDir 'storage\local_videos\curated'
$env:MPT_ROOT = $MptDir
if (-not $env:SHORT_STALE_MINUTES) { $env:SHORT_STALE_MINUTES = '45' }
if (-not $env:LONG_STALE_MINUTES) { $env:LONG_STALE_MINUTES = '180' }
if (-not $env:QUEUE_STALE_MINUTES) { $env:QUEUE_STALE_MINUTES = '360' }
New-Item -ItemType Directory -Force $env:CURATED_MATERIALS_DIR | Out-Null

$processes = @()
try {
  $env:PYTHONPATH = Join-Path $repo 'turbo-accelerator'
  $processes += Start-Process $mptPython -ArgumentList 'main.py' -WorkingDirectory $MptDir -NoNewWindow -PassThru
  Remove-Item env:PYTHONPATH
  $processes += Start-Process $Python -ArgumentList '-m', 'uvicorn', 'gateway.main:app', '--host', '127.0.0.1', '--port', '3000' -WorkingDirectory $repo -NoNewWindow -PassThru
  $processes += Start-Process $Python -ArgumentList '-m', 'gateway.generation_worker' -WorkingDirectory $repo -NoNewWindow -PassThru
  $processes += Start-Process $Python -ArgumentList '-m', 'gateway.operator_worker' -WorkingDirectory $repo -NoNewWindow -PassThru

  $ready = $false
  foreach ($attempt in 1..60) {
    try { Invoke-RestMethod 'http://127.0.0.1:3000/api/health/live' -TimeoutSec 2 | Out-Null; $ready = $true; break } catch { Start-Sleep -Seconds 1 }
  }
  if (-not $ready) { Stop-WithMessage 'O gateway não respondeu em 60 s. Veja as mensagens acima.' }
  Start-Process 'http://127.0.0.1:3000'
  Write-Host 'MoneyPrinter Cockpit em http://127.0.0.1:3000 (Ctrl+C para parar tudo).' -ForegroundColor Green
  Wait-Process -Id $processes[1].Id
} finally {
  foreach ($process in $processes) { if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue } }
}
