import socket
import struct
import threading
import logging
import http.server
import socketserver
import os
import re
import shutil
import urllib.parse
import sys
import time
import ctypes
import json
import platform
import subprocess
try:
    import tkinter as tk
    from tkinter import scrolledtext
except Exception:          # на некоторых системах tkinter недоступен
    tk = None
    scrolledtext = None
from ipaddress import IPv4Address, IPv4Network
try:
    import pystray
    from PIL import Image, ImageDraw
except Exception:
    pystray = None
    Image = None
    ImageDraw = None

# ================= НАСТРОЙКИ =================
NETWORK = IPv4Network('10.154.147.0/24')
GATEWAY = IPv4Address('10.154.147.1')
DNS_SERVERS = [IPv4Address('8.8.8.8'), IPv4Address('1.1.1.1')]
WEB_PORT = 8080
LEASE_TIME = 3600

if getattr(sys, 'frozen', False):
    BASE_DIR = os.path.dirname(sys.executable)
else:
    BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FILES_DIR = os.path.join(BASE_DIR, "files")
os.makedirs(FILES_DIR, exist_ok=True)

CHUNK = 8 * 1024 * 1024
# ===========================================

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
logger = logging.getLogger('dhcp_server')

leases = {}
used_ips = set()

# ================= DHCP =================
def ip_to_bytes(ip):
    return socket.inet_aton(str(ip))

def build_dhcp_reply(data, offered_ip, msg_type=2):
    xid = data[4:8]
    chaddr = data[28:44]
    flags = struct.unpack("!H", data[10:12])[0]
    bootp = struct.pack(
        "!BBBBIHH4s4s4s4s16s64s128s",
        2, 1, 6, 0,
        struct.unpack("!I", xid)[0],
        0, flags,
        b"\x00\x00\x00\x00",
        ip_to_bytes(offered_ip),
        b"\x00\x00\x00\x00",
        b"\x00\x00\x00\x00",
        chaddr, b"\x00" * 64, b"\x00" * 128,
    )
    opts = b"\x36\x04" + ip_to_bytes(GATEWAY)
    opts += b"\x35\x01" + bytes([msg_type])
    opts += b"\x33\x04" + struct.pack("!I", LEASE_TIME)
    opts += b"\x01\x04" + ip_to_bytes(NETWORK.netmask)
    opts += b"\x03\x04" + ip_to_bytes(GATEWAY)
    opts += b"\x06\x04" + ip_to_bytes(DNS_SERVERS[0])
    opts += b"\xff"
    return bootp + b"\x63\x82\x53\x63" + opts

def get_msg_type(data):
    i = 240
    while i < len(data):
        opt = data[i]
        if opt == 255 or i + 1 >= len(data):
            break
        ln = data[i + 1]
        if opt == 53 and ln == 1:
            return data[i + 2]
        i += 2 + ln
    return None

def send_reply(sock, reply):
    for dest in [(str(NETWORK.broadcast_address), 68), ("255.255.255.255", 68)]:
        try:
            sock.sendto(reply, dest)
        except OSError:
            pass

def unicast_reply(sock, reply, ip):
    """Ответ конкретному клиенту (полезно на Linux, где широковещание часто отсекается)."""
    try:
        sock.sendto(reply, (ip, 68))
    except OSError:
        pass

def dhcp_worker(data, addr, sock):
    try:
        if len(data) < 240:
            return
        # не отвечаем на запросы с нулевым client IP (обычно это ретрансляции/DHCPv6-solicit)
        ciaddr = data[12:16]
        if ciaddr != b"\x00\x00\x00\x00":
            return
        mac = ":".join(f"{b:02x}" for b in data[28:34])
        msg_type = get_msg_type(data)
        if msg_type == 1:
            if mac in leases:
                ip = leases[mac]
            else:
                ip = None
                for n in range(100, 201):
                    cand = f"10.154.147.{n}"
                    if cand not in used_ips:
                        ip = cand
                        break
                if ip is None:
                    logger.warning("Пул адресов исчерпан")
                    return
                leases[mac] = ip
                used_ips.add(ip)
            reply = build_dhcp_reply(data, ip, 2)
            send_reply(sock, reply)
            if addr[0] and addr[0] != "0.0.0.0":
                unicast_reply(sock, reply, addr[0])
            logger.info(f"OFFER {ip} -> {mac}")
        elif msg_type == 3:
            requested_ip = None
            i = 240
            while i < len(data):
                opt = data[i]
                if opt == 255 or i + 1 >= len(data):
                    break
                ln = data[i + 1]
                if opt == 50 and ln == 4:
                    requested_ip = socket.inet_ntoa(data[i + 2:i + 6])
                i += 2 + ln
            ip = leases.get(mac, requested_ip)
            if ip:
                reply = build_dhcp_reply(data, ip, 5)
                send_reply(sock, reply)
                if addr[0] and addr[0] != "0.0.0.0":
                    unicast_reply(sock, reply, addr[0])
                logger.info(f"ACK {ip} -> {mac}")
    except Exception as e:
        logger.exception(f"Ошибка DHCP: {e}")

def start_dhcp():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind(("0.0.0.0", 67))
    logger.info("[DHCP] Слушаю на 0.0.0.0:67")
    while True:
        data, addr = sock.recvfrom(4096)
        threading.Thread(target=dhcp_worker, args=(data, addr, sock), daemon=True).start()

# ================= FIREWALL =================
def open_firewall_ports():
    if platform.system() == "Windows":
        rules = [
            ("DHCP Server UDP 67", "UDP", "67"),
            ("DHCP Web TCP 8080", "TCP", "8080"),
        ]
        for name, proto, port in rules:
            subprocess.run(
                f'netsh advfirewall firewall delete rule name="{name}"',
                shell=True, capture_output=True
            )
            subprocess.run(
                f'netsh advfirewall firewall add rule name="{name}" '
                f'dir=in action=allow protocol={proto} localport={port}',
                shell=True, capture_output=True
            )
            logger.info(f"[FIREWALL] Открыт порт {proto} {port}")
    else:
        # Linux: пытаемся открыть порты через firewalld (если он запущен)
        try:
            r = subprocess.run(["firewall-cmd", "--state"],
                               capture_output=True, text=True, timeout=5)
            if r.stdout.strip() == "running":
                for proto, port in (("udp", "67"), ("tcp", str(WEB_PORT))):
                    subprocess.run(["firewall-cmd", "--add-port", f"{port}/{proto}"],
                                   capture_output=True, timeout=10)
                    subprocess.run(["firewall-cmd", "--permanent",
                                    "--add-port", f"{port}/{proto}"],
                                   capture_output=True, timeout=10)
                subprocess.run(["firewall-cmd", "--reload"],
                               capture_output=True, timeout=10)
                logger.info("[FIREWALL] Порты открыты через firewalld")
            else:
                logger.info("[FIREWALL] firewalld не запущен — открытие портов не требуется")
        except FileNotFoundError:
            logger.info("[FIREWALL] firewalld не установлен — пропускаем (проверьте iptables/nft manually)")
        except Exception as e:
            logger.warning(f"[FIREWALL] Не удалось настроить файрвол: {e}")

def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return str(GATEWAY)

def port_open_udp(port):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("0.0.0.0", port))
        s.close()
        return False  # порт был свободен — значит не слушается
    except OSError:
        return True

def port_open_tcp(port):
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.3)
        s.connect(("127.0.0.1", port))
        s.close()
        return True
    except OSError:
        return False

# ================= WEB =================
PAGE_HEADER = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Файлы</title>
<style>
body{font-family:sans-serif;max-width:900px;margin:20px auto;padding:0 10px}
table{width:100%;border-collapse:collapse;margin-top:10px}
td,th{padding:6px;border-bottom:1px solid #ddd;text-align:left}
a{color:#0366d6;text-decoration:none}a:hover{text-decoration:underline}
.upload{margin:20px 0;padding:15px;background:#f5f5f5;border-radius:6px}
button{padding:6px 14px;cursor:pointer}
.small{color:#666;font-size:12px}
#toasts{position:fixed;top:12px;right:12px;z-index:9999;display:flex;flex-direction:column;gap:6px}
.toast{background:#323232;color:#fff;padding:8px 30px 8px 12px;border-radius:6px;
       font-size:13px;box-shadow:0 2px 8px rgba(0,0,0,.3);max-width:260px;position:relative;}
.toast .close{position:absolute;top:4px;right:6px;cursor:pointer;font-weight:bold;
              color:#bbb;font-size:14px;line-height:1}
.toast .close:hover{color:#fff}
</style></head><body>
<h2>Файловый менеджер</h2>
<div class="upload">
<form id="uploadForm" action="/upload" method="post" enctype="multipart/form-data">
<input type="file" name="file" required>
<button type="submit">Загрузить</button>
<div class="small">Большие файлы загружаются потоково. Не закрывайте вкладку.</div>
</form>
</div>
<div id="list">__LIST__</div>
<div id="toasts"></div>
<script>
function toast(msg){
  const box = document.getElementById('toasts');
  const el = document.createElement('div');
  el.className = 'toast';
  el.innerHTML = '<span class="close" title="Закрыть">&#x2715;</span><span class="txt"></span>';
  el.querySelector('.txt').textContent = msg;
  el.querySelector('.close').onclick = () => el.remove();
  box.appendChild(el);
}
let lastSignature = null;
async function refreshList(){
  try{
    const r = await fetch('/api/list', {cache: 'no-store'});
    if(!r.ok) return;
    const data = await r.json();
    if(lastSignature !== null && data.signature !== lastSignature){
      const newOnes = data.files.filter(n => !(window.__known || []).includes(n));
      if(newOnes.length) toast('Новый файл: ' + newOnes.join(', '));
    }
    window.__known = data.files;
    lastSignature = data.signature;
    document.getElementById('list').innerHTML = data.html;
  }catch(e){}
}
(async () => {
  const r = await fetch('/api/list', {cache: 'no-store'});
  const data = await r.json();
  window.__known = data.files;
  lastSignature = data.signature;
  document.getElementById('list').innerHTML = data.html;
  setInterval(refreshList, 3000);
})();
document.getElementById('uploadForm').addEventListener('submit', e => {
  e.preventDefault();
  const input = e.target.querySelector('input[type=file]');
  const file = input.files[0];
  if(!file) return;
  const fd = new FormData();
  fd.append('file', file);
  const xhr = new XMLHttpRequest();
  xhr.open('POST', '/upload');
  xhr.onload = () => {
    if(xhr.status === 200 || xhr.status === 303){
      toast('Загрузка завершена: ' + file.name);
      input.value = '';
      refreshList();
    } else { toast('Ошибка загрузки: ' + xhr.status); }
  };
  xhr.onerror = () => toast('Ошибка сети при загрузке');
  xhr.send(fd);
});
</script>
</body></html>"""

def human_size(n):
    for unit in ['Б', 'КБ', 'МБ', 'ГБ', 'ТБ']:
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} ПБ"

def list_files_html():
    rows = []
    for name in sorted(os.listdir(FILES_DIR)):
        path = os.path.join(FILES_DIR, name)
        if not os.path.isfile(path) or name.endswith('.part'):
            continue
        size = os.path.getsize(path)
        q = urllib.parse.quote(name)
        rows.append(
            f'<tr><td><a href="/download/{q}">{name}</a></td>'
            f'<td>{human_size(size)}</td>'
            f'<td><a href="/download/{q}">скачать</a></td></tr>'
        )
    if not rows:
        rows.append('<tr><td colspan="3">Пока нет файлов</td></tr>')
    return "<table><tr><th>Имя</th><th>Размер</th><th></th></tr>" + "".join(rows) + "</table>"

def list_files_signature():
    items = []
    for name in sorted(os.listdir(FILES_DIR)):
        path = os.path.join(FILES_DIR, name)
        if not os.path.isfile(path) or name.endswith('.part'):
            continue
        try:
            items.append(f"{name}:{os.path.getsize(path)}")
        except OSError:
            pass
    return "|".join(items)

def list_files_names():
    return [n for n in sorted(os.listdir(FILES_DIR))
            if os.path.isfile(os.path.join(FILES_DIR, n)) and not n.endswith('.part')]

class FileHandler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"
    def log_message(self, fmt, *args):
        pass
    def _send_bytes(self, body, code=200, ctype='text/html; charset=utf-8'):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path in ("/", ""):
            html = PAGE_HEADER.replace('__LIST__', list_files_html())
            self._send_bytes(html)
            return
        if self.path == "/api/list":
            payload = json.dumps({
                "signature": list_files_signature(),
                "html": list_files_html(),
                "files": list_files_names(),
            }, ensure_ascii=False)
            self._send_bytes(payload, ctype='application/json; charset=utf-8')
            return
        if self.path.startswith("/download/"):
            name = urllib.parse.unquote(self.path[len("/download/"):])
            safe = os.path.basename(name)
            path = os.path.join(FILES_DIR, safe)
            if not os.path.isfile(path):
                self._send_bytes("<h1>404</h1><p>Файл не найден</p>", 404)
                return
            self._send_file(path, safe)
            return
        self._send_bytes("<h1>404</h1>", 404)
    def _send_file(self, path, name):
        size = os.path.getsize(path)
        range_header = self.headers.get('Range')
        start = 0
        end = size - 1
        status = 200
        if range_header:
            m = re.match(r'bytes=(\d*)-(\d*)', range_header)
            if m:
                if m.group(1): start = int(m.group(1))
                if m.group(2): end = int(m.group(2))
                if start > end or start >= size:
                    self.send_response(416)
                    self.send_header('Content-Range', f'bytes */{size}')
                    self.end_headers()
                    return
                status = 206
        length = end - start + 1
        self.send_response(status)
        self.send_header('Content-type', 'application/octet-stream')
        self.send_header('Content-Disposition', f'attachment; filename="{name}"')
        self.send_header('Content-Length', str(length))
        self.send_header('Accept-Ranges', 'bytes')
        self.send_header('Connection', 'close')
        if status == 206:
            self.send_header('Content-Range', f'bytes {start}-{end}/{size}')
        self.end_headers()
        sent = 0
        try:
            with open(path, 'rb') as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(CHUNK, remaining))
                    if not chunk: break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
                    sent += len(chunk)
            logger.info(f"[WEB] Отдан {name}: {human_size(sent)}")
        except (BrokenPipeError, ConnectionResetError, OSError):
            logger.info(f"[WEB] {name}: клиент прервал на {human_size(sent)}")
    def do_POST(self):
        if self.path != "/upload":
            self._send_bytes("<h1>404</h1>", 404)
            return
        ctype = self.headers.get('Content-Type', '')
        m = re.search(r'boundary="?([^";]+)"?', ctype)
        if not m:
            self._send_bytes("<h1>400</h1><p>Нет boundary</p>", 400)
            return
        boundary = m.group(1).encode('latin-1')
        try:
            total = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            total = 0
        if total > 0:
            free = shutil.disk_usage(FILES_DIR).free
            if total > free:
                self._send_bytes(f"<h1>507</h1><p>Нужно {human_size(total)}, свободно {human_size(free)}</p>", 507)
                return
        logger.info(f"[WEB] Начало загрузки от {self.client_address[0]}, объявлено {human_size(total)}")
        remaining = total
        buf = b""
        fname = None
        out = None
        part_path = None
        final_path = None
        written = 0
        delim = b"--" + boundary
        def read_more():
            nonlocal remaining
            if remaining <= 0: return b""
            n = min(CHUNK, remaining)
            chunk = self.rfile.read(n)
            if not chunk:
                remaining = 0
                return b""
            remaining -= len(chunk)
            return chunk
        while delim not in buf and remaining > 0:
            buf += read_more()
        idx = buf.find(delim)
        if idx < 0:
            self._send_bytes("<h1>400</h1><p>boundary не найден</p>", 400)
            return
        buf = buf[idx + len(delim):]
        while b"\r\n\r\n" not in buf and remaining > 0:
            buf += read_more()
        head_end = buf.find(b"\r\n\r\n")
        if head_end < 0:
            self._send_bytes("<h1>400</h1><p>Нет заголовков</p>", 400)
            return
        part_headers = buf[:head_end].decode('latin-1', errors='ignore')
        buf = buf[head_end + 4:]
        fn_m = re.search(r'filename="([^"]*)"', part_headers)
        if fn_m and fn_m.group(1):
            fname = os.path.basename(fn_m.group(1))
        if not fname:
            self._send_bytes("<h1>400</h1><p>Имя файла не найдено</p>", 400)
            return
        part_path = os.path.join(FILES_DIR, fname + ".part")
        final_path = os.path.join(FILES_DIR, fname)
        out = open(part_path, 'wb')
        tail_len = len(b"\r\n" + delim)
        try:
            while True:
                if len(buf) > tail_len:
                    safe_part = buf[:-tail_len]
                    out.write(safe_part)
                    written += len(safe_part)
                    buf = buf[-tail_len:]
                if remaining <= 0: break
                chunk = read_more()
                if not chunk: break
                buf += chunk
                end_idx = buf.find(b"\r\n" + delim)
                if end_idx >= 0:
                    out.write(buf[:end_idx])
                    written += end_idx
                    buf = buf[end_idx + len(b"\r\n" + delim):]
                    break
            out.close()
            out = None
            if os.path.exists(final_path): os.remove(final_path)
            os.rename(part_path, final_path)
            logger.info(f"[WEB] Загружен {fname}: {human_size(written)}")
        except Exception as e:
            logger.exception(f"[WEB] Ошибка загрузки: {e}")
            if out: out.close()
            if part_path and os.path.exists(part_path):
                try: os.remove(part_path)
                except OSError: pass
            self._send_bytes("<h1>500</h1><p>Ошибка загрузки</p>", 500)
            return
        self._send_bytes("OK", 200, 'text/plain; charset=utf-8')

def start_web():
    class ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
        daemon_threads = True
        allow_reuse_address = True
    with ThreadingHTTPServer(("", WEB_PORT), FileHandler) as httpd:
        logger.info(f"[WEB] Файловый менеджер: http://<IP>:{WEB_PORT}/")
        httpd.serve_forever()

# ================= GUI + TRAY =================
def _can_open_display():
    """Проверяем реально ли tkinter может подключиться к X11/Wayland.

    Под sudo доступ к дисплею часто заблокирован (Xauthority/Mit-MAGIC-COOKIE),
    и tk.Tk() падает с 'Authorization required' / 'couldn't connect to display'.
    """
    if tk is None:
        return False
    if platform.system() == "Windows":
        return True
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        return False
    try:
        r = tk.Tk()
        r.destroy()
        return True
    except Exception:
        return False


def allow_root_x11_access():
    """Разрешить root-пользователю подключаться к X-серверу текущего пользователя.

    Делаем это ОТ ИМЕНИ пользователя (sudo не даёт писать в Xauthority владельца
    сессии). Если xhost не установлен — пытаемся молча поставить, затем просто
    копируем XAUTHORITY во временный файл, читаемый root.
    Возвращаем путь к файлу авторизации, который можно передать sudo (или None).
    """
    if platform.system() != "Linux" or not os.environ.get("DISPLAY"):
        return None
    # 1) пробуем xhost (если есть)
    if shutil.which("xhost"):
        subprocess.run(["xhost", "+local:"], capture_output=True)
        subprocess.run(["xhost", "+local:root"], capture_output=True)
    else:
        logger.info("[X11] xhost не установлен — пропускаю (ставится: sudo pacman -S xorg-xhost)")
    # 2) копия XAUTHORITY, читаемая root
    src = os.environ.get("XAUTHORITY") or os.path.expanduser("~/.Xauthority")
    dst = "/tmp/.Xauthority_dhcp_run"
    try:
        if os.path.exists(src):
            shutil.copyfile(src, dst)
            os.chmod(dst, 0o644)
            return dst
    except OSError:
        pass
    return None


class App:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("DHCP + Файловый сервер")
        self.root.geometry("720x560")
        self.root.protocol("WM_DELETE_WINDOW", self.hide_to_tray)

        # --- Информационная панель ---
        info_frame = tk.LabelFrame(self.root, text="Информация о сервере", padx=10, pady=8)
        info_frame.pack(fill='x', padx=10, pady=(8, 4))

        self.ip_label = tk.Label(info_frame, text="", anchor='w', font=('Consolas', 10))
        self.ip_label.pack(fill='x')
        self.port67_label = tk.Label(info_frame, text="", anchor='w', font=('Consolas', 10))
        self.port67_label.pack(fill='x')
        self.port8080_label = tk.Label(info_frame, text="", anchor='w', font=('Consolas', 10))
        self.port8080_label.pack(fill='x')
        self.files_label = tk.Label(info_frame, text=f"Папка файлов: {FILES_DIR}", anchor='w', font=('Consolas', 9))
        self.files_label.pack(fill='x')

        # --- Статус ---
        status_frame = tk.Frame(self.root)
        status_frame.pack(fill='x', padx=10, pady=(4, 0))
        tk.Label(status_frame, text="Статус:", anchor='w').pack(side='left')
        self.status = tk.Label(status_frame, text="Запуск...", fg="orange", anchor='w')
        self.status.pack(side='left', padx=(6, 0))

        # --- Логи ---
        tk.Label(self.root, text="Логи:", anchor='w').pack(fill='x', padx=10, pady=(8, 0))
        self.log_box = scrolledtext.ScrolledText(self.root, height=16, state='disabled', font=('Consolas', 9))
        self.log_box.pack(fill='both', expand=True, padx=10, pady=(0, 8))

        # --- Кнопки ---
        btn_frame = tk.Frame(self.root)
        btn_frame.pack(fill='x', padx=10, pady=(0, 10))
        tk.Button(btn_frame, text="Обновить статус", command=self.refresh_info).pack(side='left', padx=(0, 8))
        tk.Button(btn_frame, text="Свернуть в трей", command=self.hide_to_tray).pack(side='left', padx=(0, 8))
        tk.Button(btn_frame, text="Выход", command=self.quit_app).pack(side='left')

        # --- Трей ---
        self.tray_icon = None
        self.setup_tray()

        # --- Фоновые сервисы ---
        threading.Thread(target=self._run_dhcp, daemon=True).start()
        threading.Thread(target=self._run_web, daemon=True).start()

        self._attach_log_handler()
        self._known_files = set()
        self._start_file_watcher()

        # через 2 секунды обновим панель (когда порты уже открыты)
        self.root.after(2000, self.refresh_info)

        self.root.mainloop()

    # --- лог-хендлер в текстовое поле ---
    def _attach_log_handler(self):
        class TextHandler(logging.Handler):
            def __init__(self, widget):
                super().__init__()
                self.widget = widget
            def emit(self, record):
                msg = self.format(record)
                def append():
                    self.widget.configure(state='normal')
                    self.widget.insert('end', msg + '\n')
                    self.widget.see('end')
                    self.widget.configure(state='disabled')
                self.widget.after(0, append)
        handler = TextHandler(self.log_box)
        handler.setFormatter(logging.Formatter('%(asctime)s %(message)s', datefmt='%H:%M:%S'))
        logger.addHandler(handler)

    # --- watcher новых файлов в папке ---
    def _start_file_watcher(self):
        try:
            self._known_files = set(list_files_names())
        except Exception:
            self._known_files = set()

        def loop():
            while True:
                try:
                    now = set(list_files_names())
                    new = now - self._known_files
                    if new:
                        for name in sorted(new):
                            logger.info(f"[FILE] Обнаружен новый файл: {name}")
                        self._show_toast("Новый файл: " + ", ".join(sorted(new)))
                        self._known_files = now
                except Exception:
                    pass
                threading.Event().wait(2)
        threading.Thread(target=loop, daemon=True).start()

    def _show_toast(self, message):
        """Маленькое уведомление в правом верхнем углу окна с крестиком."""
        toast = tk.Toplevel(self.root)
        toast.overrideredirect(True)
        toast.attributes('-topmost', True)
        toast.configure(bg="#323232")
        # ширина/высота
        w, h = 320, 54
        # позиция — правый верхний угол главного окна
        try:
            self.root.update_idletasks()
            x = self.root.winfo_rootx() + self.root.winfo_width() - w - 12
            y = self.root.winfo_rooty() + 12
        except Exception:
            x, y = 100, 100
        toast.geometry(f"{w}x{h}+{x}+{y}")

        msg = tk.Label(toast, text=message, fg="white", bg="#323232",
                       wraplength=w - 40, justify='left', anchor='w')
        msg.place(x=10, y=8, width=w - 40, height=h - 16)

        close_btn = tk.Label(toast, text="✕", fg="#bbb", bg="#323232",
                             font=('Segoe UI', 11, 'bold'), cursor='hand2')
        close_btn.place(x=w - 26, y=4)
        close_btn.bind("<Button-1>", lambda e: toast.destroy())
        close_btn.bind("<Enter>", lambda e: close_btn.config(fg="white"))
        close_btn.bind("<Leave>", lambda e: close_btn.config(fg="#bbb"))

        # поверх всех окон на 30 секунд, потом закрывается сам (можно закрыть крестиком)
        def auto_close():
            try:
                if toast.winfo_exists():
                    toast.destroy()
            except Exception:
                pass
        toast.after(30000, auto_close)

    def refresh_info(self):
        ip = get_local_ip()
        self.ip_label.config(text=f"IP сервера: {ip}    Шлюз: {GATEWAY}    Маска: {NETWORK.netmask}")
        p67 = "открыт" if port_open_udp(67) else "закрыт/не слушается"
        p8080 = "открыт" if port_open_tcp(8080) else "закрыт/не слушается"
        color67 = "green" if port_open_udp(67) else "red"
        color8080 = "green" if port_open_tcp(8080) else "red"
        self.port67_label.config(text=f"Порт 67/UDP (DHCP): {p67}", fg=color67)
        self.port8080_label.config(text=f"Порт 8080/TCP (Web): {p8080}", fg=color8080)
        self.status.config(text="Сервер работает", fg="green")

    def _run_dhcp(self):
        try:
            start_dhcp()
        except Exception:
            logger.exception("DHCP упал")
            self.root.after(0, lambda: self.status.config(text="DHCP ошибка", fg="red"))

    def _run_web(self):
        try:
            start_web()
        except Exception:
            logger.exception("WEB упал")
            self.root.after(0, lambda: self.status.config(text="WEB ошибка", fg="red"))

    def setup_tray(self):
        if Image is None or pystray is None:
            logger.info("[TRAY] pystray/PIL не установлены — трей отключен")
            return
        try:
            img = Image.new('RGB', (64, 64), (30, 100, 200))
            d = ImageDraw.Draw(img)
            d.rectangle([16, 16, 48, 48], fill=(255, 255, 255))
            menu = pystray.Menu(
                pystray.MenuItem("Показать окно", self.show_window, default=True),
                pystray.MenuItem("Выход", self.quit_from_tray),
            )
            self.tray_icon = pystray.Icon("dhcp_server", img, "DHCP + Файлы", menu)
            threading.Thread(target=self.tray_icon.run, daemon=True).start()
        except Exception as e:
            logger.warning(f"[TRAY] Не удалось запустить трей: {e}")
            self.tray_icon = None

    def show_window(self):
        self.root.after(0, lambda: (self.root.deiconify(), self.root.lift(), self.root.focus_force()))

    def hide_to_tray(self):
        self.root.withdraw()

    def quit_from_tray(self):
        if self.tray_icon: self.tray_icon.stop()
        self.root.after(0, self.root.destroy)

    def quit_app(self):
        if self.tray_icon: self.tray_icon.stop()
        self.root.destroy()

# ================= ПРАВА АДМИНИСТРАТОРА / ROOT =================
def is_admin():
    if platform.system() == "Windows":
        try:
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False
    # Linux/macOS: для портов <1024 (DHCP 67/UDP) нужны права root
    try:
        return os.geteuid() == 0
    except Exception:
        return True

def request_admin():
    if is_admin():
        return
    if platform.system() == "Windows":
        try:
            ctypes.windll.shell32.ShellExecuteW(
                None, "runas", sys.executable,
                " ".join([f'"{os.path.abspath(sys.argv[0])}"'] + [f'"{a}"' for a in sys.argv[1:]]),
                None, 1
            )
            sys.exit(0)
        except Exception:
            logger.warning("[ADMIN] Не удалось запросить права администратора")
    else:
        # Linux: перезапуск через pkexec (графический sudo) или sudo в терминале
        script = os.path.abspath(sys.argv[0])
        args = sys.argv[1:]
        candidates = []
        if getattr(sys, 'frozen', False):
            candidates.append([script] + args)          # собранный бинарник
        if shutil.which("python3"):
            candidates.append(["python3", script] + args)
        elif shutil.which("python"):
            candidates.append(["python", script] + args)
        for base in candidates:
            for launcher in ("pkexec", "sudo"):
                cmd = [launcher] + base
                try:
                    if launcher == "pkexec":
                        subprocess.Popen(cmd)
                    else:
                        # открываем терминал, чтобы sudo мог спросить пароль
                        term = None
                        for t in ("x-terminal-emulator", "gnome-terminal", "konsole",
                                  "xfce4-terminal", "kitty", "alacritty", "xterm"):
                            if shutil.which(t):
                                term = t
                                break
                        if term is None:
                            continue
                        if term == "gnome-terminal":
                            full = [term, "--"] + cmd
                        else:
                            full = [term, "-e", " ".join(f"'{c}'" for c in cmd)]
                        subprocess.Popen(full)
                    logger.info(f"[ADMIN] Перезапуск с правами root через {launcher}...")
                    sys.exit(0)
                except Exception:
                    continue
        logger.warning("[ADMIN] Нет прав root. Для DHCP (порт 67/UDP) запустите: sudo python3 server.py")

# ================= ЗАПУСК =================
def run_headless():
    """Работаем без GUI (нет доступа к X11/Wayland): серверы в своих потоках,
    логи — в консоль, выход по Ctrl+C."""
    stop = threading.Event()

    def dhcp_thread():
        try:
            start_dhcp()
        except Exception as e:
            logger.error(f"[DHCP] Ошибка: {e}")

    t1 = threading.Thread(target=dhcp_thread, daemon=True)
    t2 = threading.Thread(target=start_web, daemon=True)
    t1.start(); t2.start()
    logger.info("[MODE] Headless: GUI недоступно, серверы работают в консоли.")
    logger.info(f"[WEB] Файловый менеджер: http://localhost:{WEB_PORT}/")
    try:
        while not stop.is_set():
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("[EXIT] Остановка по Ctrl+C")
        stop.set()


if __name__ == "__main__":
    request_admin()
    open_firewall_ports()
    if _can_open_display():
        App()
    else:
        logger.warning("[GUI] Не удалось подключиться к дисплею "
                       f"(DISPLAY={os.environ.get('DISPLAY', '<нет>')}). "
                       "Запускаюсь без окна (headless).")
        run_headless()