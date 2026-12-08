# Проверка доступности картинок/серверов YouTube без Kami.
# Запуск: powershell -ExecutionPolicy Bypass -File ytcheck.ps1 -Label "zapret вкл"
# Запустите дважды с выключенным Happ и закрытым Kami: с включённым zapret и с остановленным (sc stop zapret).
param([string]$Label = "проверка")
$out = Join-Path $env:APPDATA "Kami\diag\ytcheck.txt"
New-Item -ItemType Directory -Force (Split-Path $out) | Out-Null
$r = @("`n===== $Label | $(Get-Date -Format 'dd.MM HH:mm:ss') =====")
$r += "Happ: " + [bool](Get-Process Happ -ErrorAction SilentlyContinue) + " | happ-tun: " + [bool](Get-NetAdapter -Name happ-tun -ErrorAction SilentlyContinue) + " | Kami: " + [bool](Get-Process kami -ErrorAction SilentlyContinue)
$r += "zapret: " + ((Get-Service zapret -ErrorAction SilentlyContinue).Status) + " | " + ((Get-CimInstance Win32_Service -Filter "Name='zapret'").PathName -split ' ')[0]
$w = "код=%{http_code} ip=%{remote_ip} tls=%{ssl_version} connect=%{time_connect}s tlsready=%{time_appconnect}s total=%{time_total}s"
$hosts = "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg", "https://yt3.ggpht.com/favicon.ico", "https://www.youtube.com/", "https://www.google.com/", "https://ya.ru/"
foreach ($u in $hosts) {
  $h = ([uri]$u).Host
  try { $ips = (Resolve-DnsName $h -Type A -DnsOnly -ErrorAction Stop | ? Type -eq 'A' | select -First 2 -ExpandProperty IPAddress) -join ',' } catch { $ips = "DNS ОШИБКА: $($_.Exception.Message)" }
  $r += "-- $h  A=$ips"
  foreach ($mode in @(@('-4'), @('-4','--tls-max','1.2'))) {
    $res = & curl.exe @mode -s -S -m 15 -o NUL -w $w $u 2>&1
    $r += "   curl $($mode -join ' '): $res"
  }
}
$r | Out-File -Append -Encoding utf8 $out
$r
Write-Host "`nСохранено в $out"