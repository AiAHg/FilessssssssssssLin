#!/usr/bin/env bash
# Запуск DHCP + файлового сервера на Linux (Arch)
# Требуется root (порт 67/UDP). Скрипт сам перезапустит себя через sudo.
set -e
cd "$(dirname "$0")"

if [ "$(id -u)" -ne 0 ]; then
    # --- Разрешаем root доступ к X11/Wayland, иначе tkinter падает с
    #     "Authorization required..." / "couldn't connect to display" ---
    if [ -n "${DISPLAY:-}" ] && ! command -v xhost >/dev/null 2>&1; then
        echo "[run] xhost не найден — ставлю xorg-xhost (нужен для доступа GUI под sudo)..."
        sudo pacman -S --noconfirm --needed xorg-xhost || true
    fi
    if command -v xhost >/dev/null 2>&1 && [ -n "${DISPLAY:-}" ]; then
        xhost +local: >/dev/null 2>&1 || true
        xhost +local:root >/dev/null 2>&1 || true
    fi
    SUDO_ARGS=""
    for var in DISPLAY WAYLAND_DISPLAY XDG_RUNTIME_DIR XDG_SESSION_TYPE DBUS_SESSION_BUS_ADDRESS; do
        [ -n "${!var:-}" ] && SUDO_ARGS="$SUDO_ARGS $var=${!var}"
    done
    # Копия XAUTHORITY, читаемая root (оригинал принадлежит пользователю)
    XAUTH_SRC="${XAUTHORITY:-$HOME/.Xauthority}"
    if [ -r "$XAUTH_SRC" ]; then
        cp -f "$XAUTH_SRC" /tmp/.Xauthority_runlinux 2>/dev/null || true
        chmod 644 /tmp/.Xauthority_runlinux 2>/dev/null || true
        SUDO_ARGS="$SUDO_ARGS XAUTHORITY=/tmp/.Xauthority_runlinux"
    fi
    exec sudo env $SUDO_ARGS python3 server.py "$@"
fi

# --- от root: проверка зависимостей ---
if ! python3 -c "import tkinter" 2>/dev/null; then
    echo "Не найден tkinter. Установите: sudo pacman -S tk"
    exit 1
fi

exec python3 server.py "$@"
