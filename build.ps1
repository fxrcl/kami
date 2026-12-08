# Сборка dist\kami.exe. Запуск: powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
Set-Location $PSScriptRoot

python -m pip install -q -r requirements.txt

# Xray-core (последний релиз) — если ещё не скачан
if (-not (Test-Path vendor\xray\xray.exe)) {
    New-Item -ItemType Directory -Force vendor\dl, vendor\xray | Out-Null
    Invoke-WebRequest https://github.com/XTLS/Xray-core/releases/latest/download/Xray-windows-64.zip -OutFile vendor\dl\xray.zip
    Expand-Archive vendor\dl\xray.zip vendor\xray -Force
}

# Флаги стран (SVG 4x3) — если ещё не скачаны
if (-not (Test-Path kami\static\flags\de.svg)) {
    New-Item -ItemType Directory -Force vendor\dl, kami\static\flags | Out-Null
    Invoke-WebRequest https://github.com/lipis/flag-icons/archive/refs/heads/main.zip -OutFile vendor\dl\flags.zip
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $z = [IO.Compression.ZipFile]::OpenRead((Resolve-Path vendor\dl\flags.zip))
    foreach ($e in $z.Entries) {
        if ($e.FullName -match '/flags/4x3/([a-z0-9-]+)\.svg$') {
            [IO.Compression.ZipFileExtensions]::ExtractToFile($e, "$PWD\kami\static\flags\$($Matches[1]).svg", $true)
        }
    }
    $z.Dispose()
}

New-Item -ItemType Directory -Force build | Out-Null
python tools\make_icon.py build\kami.ico
python -m PyInstaller --noconfirm --clean kami.spec
Write-Host "Готово: $PWD\dist\kami.exe"
