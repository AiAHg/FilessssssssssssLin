# Полный гайд: запуск и передача файлов (Arch Linux)

Проект делает две вещи:
1. **DHCP-сервер** (порт 67/UDP) — раздаёт клиентам IP-адреса из пула `10.154.147.100–201`,
   чтобы они вообще могли выйти в вашу сеть.
2. **HTTP-файловый сервер** (порт 8080/TCP) — веб-страница со списком файлов,
   скачиванием (`/download/<имя>`) и загрузкой (`/upload`) из папки `files/`.

---

## 1. Получение кода

```bash
git clone https://github.com/AiAHg/FilessssssssssssLin.git
cd FilessssssssssssLin
git pull            # если клонировали раньше — подтяните последние коммиты
```

## 2. Установка зависимостей (Arch, PEP 668 — обычный pip запрещён)

```bash
sudo pacman -S python tk xorg-xhost        # обязательно: python + GUI(tk) + доступ к X под sudo
sudo pacman -S python-pystray python-pillow  # опционально: иконка в трее (без неё всё работает)
```

Не используйте `pip install pystray pillow` без флага — Arch заблокирует (externally-managed-environment).
Если пакета нет в репозитории: `python -m venv .venv && .venv/bin/pip install pystray pillow`.

## 3. Настройка (по необходимости)

В начале `server.py`:

| Параметр       | По умолчанию                    | Что значит                          |
|----------------|---------------------------------|-------------------------------------|
| `NETWORK`      | `10.154.147.0/24`               | ваша подсеть                        |
| `GATEWAY`      | `10.154.147.1`                  | шлюз, который получают клиенты      |
| `DNS_SERVERS`  | `8.8.8.8`, `1.1.1.1`            | DNS для клиентов                    |
| `WEB_PORT`     | `8080`                          | порт файлового сервера              |
| `LEASE_TIME`   | `3600`                          | время аренды IP (сек)               |

Пулы адресов выдаются в диапазоне `.100–.201` этой же подсети.

## 4. Запуск

```bash
./run_linux.sh
```

Скрипт сам:
- даст root доступ к вашему дисплею (`xhost +local:`, проброс `DISPLAY`/`XAUTHORITY`),
- запустит `sudo python3 server.py`.

**Что должно появиться в логе:**
```
[DHCP] Слушаю на 0.0.0.0:67
[WEB] Файловый сервер: http://0.0.0.0:8080
```

### Если окно GUI всё равно не открылось
Ничего страшного — сервер автоматически перейдёт в **headless-режим**
(надпись `[MODE] Headless`): DHCP и HTTP работают из консоли, выход по Ctrl+C.
Это нормально, например, при запуске из Wayland-сессии илиTTY.

### Автозапуск как сервис systemd
```bash
sudo cp -r . /opt/dhcp-server
sudo cp dhcp-server.service /etc/systemd/system/
sudo systemctl enable --now dhcp-server
journalctl -u dhcp-server -f      # логи
```
(Сервис запускается без GUI — headless; это ожидаемо.)

## 5. Передача файлов

Все файлы лежат в папке `files/` проекта. Клиент попадает на сервер так:
получает IP от вашего DHCP → открывает в браузере `http://<IP-сервера>:8080`.

Узнать IP своей машины: `ip -br addr` (обычно это интерфейс вашей сети, напр. `eth0`/`enp*`).

### Скачать файл (браузер)
Откройте `http://<IP>:8080`, кликните «скачать» у нужного файла. Поддерживается докачка (Range).

### Скачать файл (терминал клиента)
```bash
curl -O http://10.154.147.1:8080/download/imya_fajla.zip
wget  http://10.154.147.1:8080/download/imya_fajla.zip
```

### Загрузить файл на сервер
Через веб-форму на странице, или из терминала:
```bash
curl -F "file=@./moj_fajl.pdf" http://10.154.147.1:8080/upload
```
Загрузка потоковая — можно кидать большие файлы. Идёт как `<имя>.part`, по завершении
переименовывается в `<имя>` (недокачанные `.part` в список выдачи не попадают).

Проверка списка файлов через API:
```bash
curl -s http://10.154.147.1:8080/api/list | python3 -m json.tool
```

### Быстрый перенос без сети
Можно просто положить файлы в папку `files/` на сервере — веб-интерфейс подхватит их
автоматически (листает директорию при каждом запросе).

## 6. Файрвол

- **firewalld**: скрипт пытается открыть 67/udp и 8080/tcp сам.
- **ufw**: вручную → `sudo ufw allow 67/udp && sudo ufw allow 8080/tcp`
- **голый iptables/nft** (типично для Arch): скорее всего ничего не закрыто, проверять не нужно.
  Сообщение `firewalld не установлен — пропускаем` — это норма, не ошибка.

## 7. Частые проблемы

| Симптом | Решение |
|---|---|
| `Authorization required... couldn't connect to display` | `sudo pacman -S xorg-xhost`, затем `./run_linux.sh` (или работайте в headless — серверы всё равно поднимаются) |
| `Permission denied` при bind :67 | запускайте от root: `./run_linux.sh` |
| `Address already in use` :67 | другой DHCP уже работает: `sudo systemctl disable --now dnsmasq` (или NetworkManager-DHCP) |
| `error: externally-managed-environment` от pip | ставьте через `pacman -S python-<pkg>` или venv (см. п.2) |
| Клиент не получает IP | убедитесь, что сервер в той же L2-сети, кабель/Wi-Fi в один сегмент, пул `.100–.201` не исчерпан |
| Клиент не открывает страницу | с клиента: `curl -v http://<IP>:8080` — если таймаут, смотрите файрвол сервера |

## 8. Тест-стенд дома (без реальной сети)

На одной машине можно проверить связку через network namespace:
```bash
sudo ip netns add client
sudo ip link add veth0 type veth peer name veth1
sudo ip link set veth1 netns client
sudo ip link set veth0 up
sudo ip -n client link set veth1 up
sudo python3 server.py &            # DHCP+HTTP на хосте
sudo ip netns exec client dhclient veth1   # получит 10.154.147.x
curl --interface 10.154.147.<выданный> http://10.154.147.1:8080/
```
