# DHCP + Файловый сервер (server.py)

Однофайловый сервер: раздаёт IP-адреса по **DHCP** (порт 67/UDP) и отдаёт файлы по **HTTP**
(порт 8080/TCP) из папки `files/`. Есть GUI на tkinter с логом, а также автозапуск как сервиса.

Проект работает и на **Windows**, и на **Linux (Arch)** — эта инструкция именно про Arch.

---

## 1. Установка зависимостей (Arch Linux)

```bash
sudo pacman -S python tk xorg-xhost   # tk — GUI, xorg-xhost — доступ к окну под sudo
# Опционально — иконка в системном трее. На Arch pip системный (PEP 668),
# поэтому ставьте через pacman или venv, НЕ обычным pip:
sudo pacman -S python-pystray python-pillow
# либо: python -m venv .venv && .venv/bin/pip install pystray pillow
```

Без `pystray`/`pillow` всё работает — просто не будет трей-иконки.
Без `tk` сервер тоже работает — он запустится в **headless-режиме** (логи в консоль, веб-интерфейс на http://localhost:8080).

## 2. Настройка

Все параметры — в начале `server.py` (блок «НАСТРОЙКИ»):

| Переменная    | По умолчанию            | Что значит                                  |
|---------------|-------------------------|---------------------------------------------|
| `NETWORK`     | `10.154.147.0/24`       | Сеть, адресам из которой раздаётся DHCP     |
| `GATEWAY`     | `10.154.147.1`          | Шлюз и DNS, которые получают клиенты        |
| `DNS_SERVERS` | `8.8.8.8`, `1.1.1.1`    | DNS-серверы для клиентов                    |
| `WEB_PORT`    | `8080`                  | Порт HTTP-раздачи файлов                    |
| `LEASE_TIME`  | `3600`                  | Время аренды адреса в секундах              |

Файлы для раздачи кладите в папку **`files/`** рядом со `server.py`
(список доступен также по адресу `http://<IP-сервера>:8080/`).

## 3. Запуск

Серверу нужны права root (порт 67/udp < 1024).

### Вариант А — одной командой (рекомендуется)

```bash
chmod +x run_linux.sh   # один раз
./run_linux.sh
```

Скрипт сам перезапустит себя через `sudo` и проверит наличие tkinter.

### Вариант Б — вручную

```bash
sudo python3 server.py
```

Откроется окно с логом; там же видно статус портов и выданные аренды.

### Вариант В — фоновый сервис systemd (автозапуск)

⚠️ Важно: интерфейс программы — это окно tkinter, поэтому **в headless-режиме
(без X11/Wayland, например чистый systemd-сервис) запускаться не будет** — используйте
этот вариант только если на машине есть графическая сессия, либо запускайте из терминала.

Для автозапуска при загрузке системы:

```bash
sudo mkdir -p /opt/dhcp-server
sudo cp server.py run_linux.sh dhcp-server.service /opt/dhcp-server/
sudo cp -r files /opt/dhcp-server/

sudo systemctl daemon-reload
sudo systemctl enable --now dhcp-server

# посмотреть лог:
journalctl -u dhcp-server -f
```

Файл `dhcp-server.service` уже лежит в проекте — при необходимости поправьте пути
(`WorkingDirectory` / `ExecStart`) под своё расположение.

## 4. Файрвол

На Windows скрипт сам открывает порты через `netsh`.
На Linux: если запущен **firewalld**, скрипт попробует открыть 67/udp и 8080/tcp сам.
Если у вас **ufw**:

```bash
sudo ufw allow 67/udp
sudo ufw allow 8080/tcp
```

Если файрвол не настроен вообще — ничего делать не нужно.

## 5. Частые проблемы

| Симптом                                   | Решение                                                        |
|-------------------------------------------|----------------------------------------------------------------|
| `ModuleNotFoundError: No module named 'tkinter'` | `sudo pacman -S tk`                                     |
| `Permission denied` при привязке к :67    | запускайте через `sudo` или `./run_linux.sh`                   |
| Клиенты не получают адреса                | убедитесь, что сервер в той же сети/L2, что клиенты, и порт 67/udp открыт; отключите другой DHCP-сервер (dnsmasq, ISC) |
| Нет иконки в трее                         | `pip install pystray pillow`; на некоторых DE нужен пакет `appindicator` (`yay -S libappindicator-gtk3`) |
| Конфликт с `dnsmasq`/`systemd-networkd`   | `sudo systemctl stop dnsmasq` (или освободите порт 67)         |

## 6. Структура проекта

```
server.py             — сам сервер (вся логика)
run_linux.sh          — запуск на Linux (sudo + проверки)
requirements.txt      — необязательные pip-зависимости (pystray, pillow)
dhcp-server.service   — unit-файл systemd для автозапуска
files/                — раздаваемые файлы (HTTP :8080)
admin.manifest        — манифест UAC для сборки exe на Windows
DHCP_Server.spec      — spec PyInstaller (сборка .exe / бинарника)
```

## 7. Сборка исполняемого файла (опционально)

```bash
pip install pyinstaller
pyinstaller DHCP_Server.spec        # результат в dist/
```

На Windows та же команда соберёт .exe с запросом прав администратора (через `admin.manifest`).
