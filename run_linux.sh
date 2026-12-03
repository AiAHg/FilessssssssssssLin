#!/usr/bin/env bash
# Запуск DHCP + файлового сервера на Linux (Arch)
# Требуется root (порт 67/UDP). Скрипт сам перезапустит себя через sudo.
set -e
cd "$(dirname "$0")"

if [ "$(id -u)" -ne 0 ]; then
    exec sudo python3 server.py "$@"
fi

# проверка наличия tkinter
if ! python3 -c "import tkinter" 2>/dev/null; then
    echo "Не найден tkinter. Установите: sudo pacman -S tk"
    exit 1
fi

exec python3 server.py "$@"
