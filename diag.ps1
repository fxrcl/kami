# Диагностика Kami. Запуск:
#   powershell -ExecutionPolicy Bypass -File diag.ps1            # режим «весь ПК»
#   powershell -ExecutionPolicy Bypass -File diag.ps1 -Apps      # VPN только для cmd.exe, замеры от остальных программ
# Перед запуском закройте Kami (в трее: «Выход») и Happ.
param([string]$Server = "Франкфурт", [switch]$Apps)
$exe = Join-Path $PSScriptRoot "dist\kami.exe"
if (-not (Test-Path $exe)) { Write-Host "Нет $exe — сначала соберите: build.ps1"; exit 1 }
$args2 = @("--diag")
if ($Apps) { $args2 += "--apps" }
$args2 += "`"$Server`""
Write-Host "Диагностика через сервер '$Server' займёт ~2-3 минуты. В конце Kami сам выключит VPN."
Start-Process $exe -ArgumentList $args2 -Verb RunAs -Wait
$report = Join-Path $env:APPDATA "Kami\diag\report.txt"
if (Test-Path $report) { Write-Host "Готово: $report" } else { Write-Host "Отчёт не найден — см. $env:APPDATA\Kami\kami.log" }