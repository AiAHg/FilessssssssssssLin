#!/usr/bin/env bash
# Запуск DHCP + файлового сервера на Linux (Arch)
# Требуется root (порт 67/UDP). Скрипт сам перезапустит себя через sudo.
set -e
cd "$(dirname "$0")"

if [ "$(id -u)" -ne 0 ]; then
    # Пробрасываем доступ к X11/Wayland в sudo, иначе tkinter не сможет
    # подключиться к дисплею ("Authorization required... / couldn't connect to display")
    if command -v xhost >/dev/null 2>&1 && [ -n "${DISPLAY:-}" ]; then
        xhost +local:root >/dev/null 2>&1 || true
    fi
    SUDO_ENV=""
    for var in DISPLAY XAUTHORITY WAYLAND_DISPLAY XDG_RUNTIME_DIR XDG_SESSION_TYPE DBUS_SESSION_BUS_ADDRESS; do
        [ -n "${!var:-}" ] && SUDO_ENV="$SUDO_ENV $var=${!var}"
    done
    # XAUTHORITY от обычного пользователя root читать не сможет — делаем копию
    if [ -n "${XAUTHORITY:-}" ] && [ -r "${XAUTHORITY}" ]; then
        cp -f "$XAUTHORITY" /tmp/.Xauthority_runlinux 2>/dev/null && \
        chmod 644 /tmp/.Xauthority_runlinux 2>/dev/null && \
        SUDO_ENV="${SUDO_ENV//XAUTHORITY=$XAUTHORITY/XAUTHORITY=/tmp/.Xauthority_runlinux}"
    fi
    exec sudo env $SUDO_ENV python3 server.py "$@"
fi

# проверка наличия tkinter
if ! python3 -c "import tkinter" 2>/dev/null; then
    echo "Не найден tkinter. Установите: sudo pacman -S tk"
    exit 1
fi

exec python3 server.py "$@"
