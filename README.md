<div align="center">

<img src="assets/readme/banner.png" alt="kami: цветок из символов превращается в слово kami" width="100%">

# `[K] kami`

**Свой VPN-сервер для каждой программы. Всё остальное — напрямую.**

VPN-клиент на [Xray-core](https://github.com/XTLS/Xray-core) для Windows: Chrome через Франкфурт, Telegram через Вену,
игры — самым быстрым путём, а система и всё, что вы не выбрали, — без VPN.

[![release](https://img.shields.io/github/v/release/fxrcl/kami?style=flat-square&color=6a37c4&label=версия)](https://github.com/fxrcl/kami/releases/latest)
[![downloads](https://img.shields.io/github/downloads/fxrcl/kami/total?style=flat-square&color=4b2391&label=скачиваний)](https://github.com/fxrcl/kami/releases)
![windows](https://img.shields.io/badge/windows-10%20%7C%2011%20x64-2a1f3d?style=flat-square)
![xray](https://img.shields.io/badge/на%20базе-Xray--core-2a1f3d?style=flat-square)

### [`[ ↓ скачать kami.exe ]`](https://github.com/fxrcl/kami/releases/latest/download/kami.exe) &nbsp; [`[ сайт ]`](https://fxrcl.github.io/kami/)

</div>

---

## ── возможности

<table>
<tr>
<td width="50%" valign="top">

### программы
Каждой открытой программе — свой сервер из подписки, в один клик. Работает как TUN-VPN: программам не нужны настройки прокси, а всё, что вы не выбрали, идёт напрямую.

</td>
<td width="50%"><img src="assets/readme/apps.png" alt="Список программ: у каждой свой сервер"></td>
</tr>
<tr>
<td><img src="assets/readme/console.png" alt="Дерево процессов: программы из консоли наследуют её сервер"></td>
<td valign="top">

### консоли и claude code
Включили VPN для PowerShell — через него пойдёт всё, что вы из неё запускаете: Claude Code, git, curl, python. Новые процессы подхватываются на лету, без обрыва соединения.

</td>
</tr>
<tr>
<td valign="top">

### сайты
Вставьте ссылку — сайт пойдёт через VPN вместе со всем, что подгружает. Для YouTube это 178 доменов: превью, видео, аватарки. Или заблокируйте сайт, пока VPN включён.

</td>
<td><img src="assets/readme/sites.png" alt="Сайты: youtube.com через VPN, другой сайт заблокирован"></td>
</tr>
<tr>
<td><img src="assets/readme/game.png" alt="Замер пинга до сервера CS2 через разные пути"></td>
<td valign="top">

### ⚡ лучший путь для игр
Выберите для игры «авто» — kami замерит пинг до игрового сервера напрямую и через каждый ваш сервер и пустит игру самым быстрым путём. Сделано в первую очередь для CS2.

</td>
</tr>
</table>

**и ещё**

| | |
|---|---|
| `[/ весь пк \]` | одна кнопка пускает через VPN весь компьютер, включая DNS |
| подписка по ссылке | как в Happ: JSON-конфиги Xray и ссылки `vless` `trojan` `vmess` `ss`, обновляется сама |
| `[ping]` | реальная задержка через каждый сервер, а не «стук» в порт |
| zapret | сайты из его списков идут напрямую, сам zapret можно привязать к сетевой карте |
| трей | крестик сворачивает окно, VPN работает в фоне |
| IPv6 | без IPv6 у провайдера туннель работает только по IPv4 — сайты не «зависают» |
| интро | ASCII-цветок при запуске, отключается в настройках |

## ── как начать

1. **Скачайте [`kami.exe`](https://github.com/fxrcl/kami/releases/latest/download/kami.exe)** и запустите. Нужны права администратора: без них Windows не даст создать VPN-адаптер.
2. **Вставьте ссылку на подписку** вашего VPN-провайдера — серверы с флагами появятся слева.
3. **Выберите сервер программе**: нажмите `[ напрямую ▾]` рядом с ней.

> [!NOTE]
> Windows может показать «Система Windows защитила ваш компьютер»: kami пока не подписан сертификатом разработчика.
> Нажмите **«Подробнее» → «Выполнить в любом случае»**.

## ── как устроено

```
программы ─► TUN-адаптер «Kami» (xray)
                ├─ chrome.exe            ─► SOCKS ─► xray «Франкфурт»  (конфиг из подписки как есть)
                ├─ telegram.exe          ─► SOCKS ─► xray «Вена»
                ├─ cs2.exe (⚡ авто)      ─► игровой маршрутизатор ─► лучший путь по замеру
                ├─ сайты из списка       ─► через свой сервер / блок
                └─ всё остальное         ─► напрямую, через физический адаптер
```

Каждый сервер подписки запускается отдельным `xray.exe` со своим конфигом без изменений — балансировщики, правила для `.ru`, Hysteria и fragment работают так же, как у провайдера. Правила меняются на лету через API Xray, без перезапуска туннеля.

Интерфейс — Django + HTML/CSS/JS в окне [pywebview](https://pywebview.flowrl.com/), всё собрано в один `exe` через PyInstaller.

## ── сборка из исходников

```powershell
pip install -r requirements.txt
powershell -ExecutionPolicy Bypass -File build.ps1   # скачает Xray-core и соберёт dist\kami.exe
python -m pytest tests                              # тесты (нужен vendor\xray, его скачивает build.ps1)
python -m kami.app                                  # запуск из исходников
```

`$env:KAMI_EXE_NAME = "kami-v1.2"` перед сборкой — собрать под другим именем, не трогая запущенный `kami.exe`.

Сайт лежит в [`site/`](site) и публикуется на GitHub Pages workflow-файлом [`.github/workflows/pages.yml`](.github/workflows/pages.yml).

## ── ограничения

- Только Windows 10/11 x64, нужны права администратора.
- Программы различаются по имени exe: две консоли `cmd.exe` пойдут через один сервер.
- «Лучший путь» работает для серверов по IP; официальный матчмейкинг CS2 идёт через сеть Valve и на замер не отвечает.
- В режиме «по программам» DNS-запросы делает система — они идут напрямую.

## ── благодарности

[Xray-core](https://github.com/XTLS/Xray-core) (MPL-2.0) · [Wintun](https://www.wintun.net/) · [flag-icons](https://github.com/lipis/flag-icons) (MIT) · [pywebview](https://github.com/r0x0r/pywebview) · Django

<div align="center">
<br>
<sub><b>[K]</b> kami · by <a href="https://t.me/fxrcl">fxrcl</a></sub>
</div>
