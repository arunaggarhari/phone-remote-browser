#!/usr/bin/env python3
"""
Phone Remote Browser / Remote Loop: control your own devices from a browser.

One private link, every device:
- Android phone host: live screen, tap, swipe, apps, camera (over ADB).
- Computer host (Linux / Windows / macOS): live desktop, mouse, keyboard.
- Any browser is the viewer: iPhone, Android phone, tablet, laptop, PC.
- Other machines running this server can be listed in DEVICES, so one
  link becomes the hub for the whole loop: phone to computer, computer
  to phone, phone to phone, Linux to everything.

Every route requires a secret token. Anyone with the link has full
control of the phone and the computer, so treat the link like a password.

Configuration is through environment variables, see .env.example.
"""

import io
import json
import os
import platform
import re
import secrets
import shlex
import socket
import struct
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def env(name, default=""):
    return os.environ.get(name, default).strip()


HOST = env("HOST", "127.0.0.1")
PORT = int(env("PORT", "8917"))
ADB_BIN = env("ADB_BIN", "adb")
# ADB target: "192.168.1.50:5555", a Tailscale IP:port, or a USB serial.
# Empty means: use the first device `adb devices` reports.
PHONE = env("PHONE_ADB")
SCRCPY_JAR = env("SCRCPY_JAR", os.path.join(BASE_DIR, "scrcpy-server.jar"))
SCRCPY_VERSION = env("SCRCPY_VERSION", "3.3.4")
MAX_SIZE = env("MAX_SIZE", "720")
VIDEO_BIT_RATE = env("VIDEO_BIT_RATE", "4000000")
MAX_FPS = env("MAX_FPS", "30")
JPEG_QUALITY = int(env("JPEG_QUALITY", "42"))
CAMERA_PACKAGE = env("CAMERA_PACKAGE")  # e.g. com.oplus.camera, optional
SHUTTER_X = float(env("SHUTTER_X", "0.5"))
SHUTTER_Y = float(env("SHUTTER_Y", "0.86"))
DEBUG = env("DEBUG") == "1"
STREAM_MODE = env("STREAM_MODE", "auto")  # auto | scrcpy | screencap
ENABLE_DESKTOP = env("ENABLE_DESKTOP", "1") != "0"
DESKTOP_MAX_W = int(env("DESKTOP_MAX_W", "1280"))
DESKTOP_FPS = float(env("DESKTOP_FPS", "15"))
COMPUTER_NAME = env("COMPUTER_NAME", platform.node() or platform.system())


def parse_devices(raw):
    """DEVICES=Name=https://link/?t=token,Other=https://..."""
    devices = []
    for part in raw.split(","):
        part = part.strip()
        if "=" in part:
            name, url = part.split("=", 1)
            if name.strip() and url.strip().startswith(("http://", "https://")):
                devices.append({"name": name.strip(), "url": url.strip()})
    return devices


OTHER_DEVICES = parse_devices(env("DEVICES"))
PROTECTED_PACKAGES = {
    p.strip()
    for p in env(
        "PROTECTED_PACKAGES",
        "com.android.launcher,com.tailscale.ipn,com.termux",
    ).split(",")
    if p.strip()
}

TOKEN_FILE = os.path.expanduser(env("TOKEN_FILE", "~/.phone-remote-token"))
TOKEN = env("TOKEN")
if not TOKEN:
    if os.path.exists(TOKEN_FILE):
        with open(TOKEN_FILE) as f:
            TOKEN = f.read().strip()
    if not TOKEN:
        TOKEN = secrets.token_urlsafe(24)
        with open(TOKEN_FILE, "w") as f:
            f.write(TOKEN)
        os.chmod(TOKEN_FILE, 0o600)

_lock = threading.Lock()
_apps_cache = {"t": 0.0, "apps": []}
_screen = {"w": int(env("SCREEN_W", "0") or 0), "h": int(env("SCREEN_H", "0") or 0)}


def log(message):
    if DEBUG:
        print(message, flush=True)


def adb(*args, timeout=20):
    cmd = [ADB_BIN]
    if PHONE:
        cmd += ["-s", PHONE]
    return subprocess.run(cmd + list(args), capture_output=True, timeout=timeout)


def ensure():
    """Make sure the ADB connection to the phone is up."""
    try:
        r = adb("get-state", timeout=8)
        if b"device" in r.stdout:
            return True
    except Exception:
        pass
    if PHONE and ":" in PHONE:
        try:
            subprocess.run(
                [ADB_BIN, "connect", PHONE], capture_output=True, timeout=15
            )
            r = adb("get-state", timeout=8)
            return b"device" in r.stdout
        except Exception:
            return False
    return False


def screen_size():
    """Real phone resolution, auto-detected once (override: SCREEN_W/H)."""
    if _screen["w"] and _screen["h"]:
        return _screen["w"], _screen["h"]
    ensure()
    try:
        r = adb("shell", "wm", "size", timeout=10)
        sizes = re.findall(r"(\d+)x(\d+)", r.stdout.decode(errors="ignore"))
        if sizes:
            w, h = (int(x) for x in sizes[-1])  # override size wins if set
            _screen.update(w=w, h=h)
            return w, h
    except Exception:
        pass
    return 1080, 2400


def clamp01(value):
    return max(0.0, min(1.0, float(value)))


# ---------------------------------------------------------------------------
# Live stream: scrcpy-server (H.264) -> PyAV decode -> MJPEG frames.
# MJPEG plays in every browser, including iPhone Safari, with no plugins.
# Taps run on separate threads, so control never waits for the stream.
# ---------------------------------------------------------------------------
_stream = {
    "frame": None, "seq": 0, "t": 0.0, "fps": 0.0, "kbps": 0.0,
    "w": 0, "h": 0, "clients": 0, "err": "", "pkts": 0,
    "decoded": 0, "bytes_in": 0, "bytes_out": 0, "enc_ms": 0,
}
_stream_cond = threading.Condition()
FORWARD_PORT = int(env("FORWARD_PORT", "27183"))


def _read_exact(sock, n):
    buf = b""
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise IOError("scrcpy socket closed")
        buf += chunk
    return buf


def _stream_screencap():
    """Slow fallback stream (about 2-5 fps) with no PyAV or scrcpy.

    This is what makes phone-to-phone possible: an Android phone running
    this server in Termux cannot easily install PyAV, but it can run adb
    screencap against the other phone.
    """
    from PIL import Image

    if not ensure():
        raise ConnectionError("phone not reachable over ADB")
    times, sizes = [], []
    while True:
        r = adb("exec-out", "screencap", "-p", timeout=15)
        if len(r.stdout) < 1000:
            raise ConnectionError("screencap returned no frame")
        img = Image.open(io.BytesIO(r.stdout)).convert("RGB")
        img.thumbnail((int(MAX_SIZE), int(MAX_SIZE) * 3))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=JPEG_QUALITY, subsampling=2)
        frame = buf.getvalue()
        now = time.time()
        times.append(now)
        sizes.append(len(frame))
        while times and now - times[0] > 3:
            times.pop(0)
            sizes.pop(0)
        with _stream_cond:
            _stream.update(
                frame=frame, t=now, w=img.width, h=img.height, err="",
                fps=round(len(times) / 3.0, 1),
                kbps=round(sum(sizes) * 8 / 3000.0),
            )
            _stream["seq"] += 1
            _stream["decoded"] += 1
            _stream["bytes_out"] += len(frame)
            _stream_cond.notify_all()
        time.sleep(0.15)


def _stream_once():
    if STREAM_MODE == "screencap":
        return _stream_screencap()
    if STREAM_MODE == "auto":
        try:
            import av  # noqa: F401
        except Exception:
            return _stream_screencap()
    if not os.path.exists(SCRCPY_JAR):
        raise FileNotFoundError(
            "scrcpy-server.jar missing. Run ./setup.sh to download it."
        )
    if not ensure():
        raise ConnectionError("phone not reachable over ADB")
    adb("push", SCRCPY_JAR, "/data/local/tmp/scrcpy-server.jar", timeout=30)
    adb("forward", "--remove", f"tcp:{FORWARD_PORT}", timeout=10)
    adb("forward", f"tcp:{FORWARD_PORT}", "localabstract:scrcpy", timeout=10)
    server_cmd = (
        "CLASSPATH=/data/local/tmp/scrcpy-server.jar app_process / "
        f"com.genymobile.scrcpy.Server {SCRCPY_VERSION} tunnel_forward=true "
        f"audio=false control=false max_size={MAX_SIZE} "
        f"video_bit_rate={VIDEO_BIT_RATE} max_fps={MAX_FPS}"
    )
    srv = subprocess.Popen(
        [ADB_BIN] + (["-s", PHONE] if PHONE else []) + ["shell", server_cmd],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        time.sleep(1.5)
        sock = socket.create_connection(("127.0.0.1", FORWARD_PORT), timeout=10)
        sock.settimeout(15)
        _read_exact(sock, 1)    # dummy byte
        _read_exact(sock, 64)   # device name
        codec = _read_exact(sock, 4)
        w, h = struct.unpack(">II", _read_exact(sock, 8))
        if codec != b"h264":
            raise IOError(f"unexpected codec {codec!r}")
        with _stream_cond:
            _stream.update(w=w, h=h, err="")
        # PyAV decodes each packet immediately; an ffmpeg pipe stalls on
        # this stream's identical timestamps.
        import av
        from av.video.reformatter import VideoReformatter

        parser = av.CodecContext.create("h264", "r")
        decoder = av.CodecContext.create("h264", "r")
        decoder.thread_count = 1
        reformatter = VideoReformatter()
        times, sizes = [], []
        while True:
            hdr = _read_exact(sock, 12)
            size = struct.unpack(">I", hdr[8:12])[0]
            payload = _read_exact(sock, size)
            with _stream_cond:
                _stream["pkts"] += 1
                _stream["bytes_in"] += size
            for pkt in parser.parse(payload):
                for fr in decoder.decode(pkt):
                    _stream["decoded"] += 1
                    now = time.time()
                    t0 = time.time()
                    out = reformatter.reformat(
                        fr, format="rgb24",
                        src_colorspace="ITU709", dst_colorspace="ITU709",
                    )
                    buf = io.BytesIO()
                    out.to_image().save(
                        buf, "JPEG", quality=JPEG_QUALITY, subsampling=2
                    )
                    frame = buf.getvalue()
                    times.append(now)
                    sizes.append(len(frame))
                    while times and now - times[0] > 3:
                        times.pop(0)
                        sizes.pop(0)
                    with _stream_cond:
                        _stream["frame"] = frame
                        _stream["seq"] += 1
                        _stream["t"] = now
                        _stream["bytes_out"] += len(frame)
                        _stream["fps"] = round(len(times) / 3.0, 1)
                        _stream["kbps"] = round(sum(sizes) * 8 / 3000.0)
                        _stream["enc_ms"] = round((time.time() - t0) * 1000)
                        _stream_cond.notify_all()
    finally:
        try:
            srv.kill()
        except Exception:
            pass


def _stream_loop():
    while True:
        try:
            _stream_once()
        except Exception as e:
            with _stream_cond:
                _stream["err"] = f"{type(e).__name__}: {e}"[:300]
            log(f"stream error: {e}")
        time.sleep(2)


# ---------------------------------------------------------------------------
# Apps, photos, clear-all
# ---------------------------------------------------------------------------
KNOWN_APPS = {
    "com.whatsapp": "WhatsApp", "com.android.chrome": "Chrome",
    "com.google.android.youtube": "YouTube", "com.google.android.gm": "Gmail",
    "com.android.settings": "Settings", "com.google.android.apps.maps": "Maps",
    "com.instagram.android": "Instagram", "org.telegram.messenger": "Telegram",
    "com.facebook.katana": "Facebook", "com.google.android.dialer": "Phone",
    "com.google.android.apps.messaging": "Messages",
    "com.android.vending": "Play Store",
    "com.google.android.apps.photos": "Photos",
    "com.spotify.music": "Spotify",
}


def app_list():
    if time.time() - _apps_cache["t"] < 300 and _apps_cache["apps"]:
        return _apps_cache["apps"]
    ensure()
    try:
        r = adb("shell", "pm", "list", "packages", "-3", timeout=30)
        pkgs = [
            line[8:].strip()
            for line in r.stdout.decode(errors="ignore").splitlines()
            if line.startswith("package:")
        ]
    except Exception:
        pkgs = []
    apps = [
        {
            "pkg": p,
            "name": KNOWN_APPS.get(
                p, p.split(".")[-1].replace("_", " ").title()
            ),
        }
        for p in sorted(pkgs)
    ]
    apps.sort(key=lambda a: a["name"].lower())
    _apps_cache.update(t=time.time(), apps=apps)
    return apps


def latest_photo():
    ensure()
    r = adb(
        "shell",
        "ls -t /sdcard/DCIM/Camera/*.jpg /sdcard/DCIM/Camera/*.jpeg "
        "/sdcard/DCIM/Camera/*.heic /sdcard/DCIM/*/*.jpg "
        "/sdcard/DCIM/*/*.heic 2>/dev/null | head -1",
        timeout=15,
    )
    lines = r.stdout.decode(errors="ignore").strip().splitlines()
    if not lines:
        return None, None
    path = lines[0].strip()
    if not path.startswith("/sdcard/DCIM/") or any(
        c in path for c in ";|&$`\"'\\"
    ):
        return None, None
    r2 = adb("exec-out", "cat", path, timeout=30)
    if len(r2.stdout) < 1000:
        return path, None
    data = r2.stdout
    if path.lower().endswith(".heic"):
        # Many phones save HEIC; convert so browsers can show it.
        try:
            import tempfile

            with tempfile.TemporaryDirectory() as td:
                src = os.path.join(td, "in.heic")
                dst = os.path.join(td, "out.jpg")
                with open(src, "wb") as f:
                    f.write(data)
                subprocess.run(
                    ["heif-convert", "-q", "90", src, dst],
                    capture_output=True, timeout=60,
                )
                if os.path.exists(dst) and os.path.getsize(dst) > 1000:
                    with open(dst, "rb") as f:
                        data = f.read()
                    path = path.rsplit(".", 1)[0] + ".jpg"
        except Exception:
            pass
    return path, data


def recent_count():
    r = adb("shell", "dumpsys activity recents | grep -c 'Recent #'", timeout=15)
    try:
        return int(r.stdout.decode(errors="ignore").strip().splitlines()[-1])
    except Exception:
        return -1


def clear_all_apps():
    """Close every recent app except PROTECTED_PACKAGES.

    The launcher's own "close all" also kills Tailscale/Termux, which
    would kill this remote itself, so tasks are removed one by one.
    """
    ensure()
    w, h = screen_size()
    adb("shell", "input", "keyevent", "224", timeout=10)  # wake
    time.sleep(0.6)
    adb("shell", "input", "swipe", str(w // 2), str(int(h * 0.79)),
        str(w // 2), str(int(h * 0.29)), "300", timeout=10)
    time.sleep(0.8)
    adb("shell", "input", "keyevent", "3", timeout=10)  # Home
    time.sleep(0.8)
    r = adb("shell", "dumpsys activity recents | grep 'Recent #'", timeout=15)
    tasks = re.findall(
        r"Task\{[^#]*#(\d+) type=\w+ [AI]=[\d:]*([\w.]+)",
        r.stdout.decode(errors="ignore"),
    )
    closed = 0
    for task_id, pkg in tasks:
        if pkg in PROTECTED_PACKAGES:
            continue
        adb("shell", "cmd", "activity", "stack", "remove", task_id, timeout=10)
        closed += 1
    time.sleep(1)
    after = recent_count()
    return {
        "ok": after >= 0 and after <= len(tasks),
        "before": len(tasks), "after": after, "closed": closed,
    }


def wake_phone():
    w, h = screen_size()
    adb("shell", "input", "keyevent", "224")
    time.sleep(0.6)
    adb("shell", "input", "swipe", str(w // 2), str(int(h * 0.79)),
        str(w // 2), str(int(h * 0.29)), "300")


# ---------------------------------------------------------------------------
# Computer host: this machine's desktop (Linux / Windows / macOS).
# Capture with mss, mouse and keyboard with pynput. On Linux this needs
# an X11 session; Wayland blocks global capture and input by design.
# On macOS, grant Screen Recording and Accessibility permission to the
# terminal or Python running this server.
# ---------------------------------------------------------------------------
_desktop = {
    "frame": None, "seq": 0, "t": 0.0, "fps": 0.0, "w": 0, "h": 0,
    "clients": 0, "err": "", "monitor": None,
}
_desktop_cond = threading.Condition()
_input = {"mouse": None, "keyboard": None, "err": ""}


def _desktop_loop():
    while True:
        try:
            _desktop_once()
        except Exception as e:
            with _desktop_cond:
                _desktop["err"] = f"{type(e).__name__}: {e}"[:300]
            log(f"desktop stream error: {e}")
        time.sleep(2)


def _desktop_once():
    import mss
    from PIL import Image

    interval = 1.0 / max(1.0, DESKTOP_FPS)
    times = []
    with getattr(mss, "MSS", mss.mss)() as sct:
        monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
        with _desktop_cond:
            _desktop["monitor"] = dict(monitor)
            _desktop["err"] = ""
        while True:
            t0 = time.time()
            shot = sct.grab(monitor)
            img = Image.frombytes("RGB", shot.size, shot.rgb)
            if img.width > DESKTOP_MAX_W:
                img.thumbnail((DESKTOP_MAX_W, DESKTOP_MAX_W * 2))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=JPEG_QUALITY, subsampling=2)
            frame = buf.getvalue()
            now = time.time()
            times.append(now)
            while times and now - times[0] > 3:
                times.pop(0)
            with _desktop_cond:
                _desktop.update(
                    frame=frame, t=now, w=img.width, h=img.height,
                    fps=round(len(times) / 3.0, 1),
                )
                _desktop["seq"] += 1
                _desktop_cond.notify_all()
            time.sleep(max(0.0, interval - (time.time() - t0)))


def _controllers():
    if _input["mouse"] is None:
        from pynput import keyboard, mouse

        _input["mouse"] = mouse.Controller()
        _input["keyboard"] = keyboard.Controller()
        _input["mouse_mod"] = mouse
        _input["keyboard_mod"] = keyboard
    return _input


def _desktop_xy(x, y):
    with _desktop_cond:
        m = _desktop["monitor"] or {"left": 0, "top": 0, "width": 1920, "height": 1080}
    return (
        int(m["left"] + clamp01(x) * m["width"]),
        int(m["top"] + clamp01(y) * m["height"]),
    )


DESKTOP_KEYS = {
    "enter", "esc", "tab", "backspace", "delete", "space",
    "up", "down", "left", "right", "home", "end", "page_up", "page_down",
    "ctrl", "alt", "shift", "cmd",
}
DESKTOP_HOTKEYS = {
    ("ctrl", "c"), ("ctrl", "v"), ("ctrl", "x"), ("ctrl", "a"),
    ("ctrl", "z"), ("ctrl", "s"), ("alt", "tab"), ("cmd", "c"),
    ("cmd", "v"), ("cmd", "a"),
}


def desktop_action(path, body):
    ctl = _controllers()
    mouse, keyboard = ctl["mouse"], ctl["keyboard"]
    Button = ctl["mouse_mod"].Button
    Key = ctl["keyboard_mod"].Key
    if path == "/api/desktop/move":
        mouse.position = _desktop_xy(body["x"], body["y"])
    elif path == "/api/desktop/click":
        mouse.position = _desktop_xy(body["x"], body["y"])
        button = {"left": Button.left, "right": Button.right,
                  "middle": Button.middle}.get(body.get("button", "left"), Button.left)
        mouse.click(button, 2 if body.get("double") else 1)
    elif path == "/api/desktop/drag":
        mouse.position = _desktop_xy(body["x1"], body["y1"])
        mouse.press(Button.left)
        try:
            for i in range(1, 11):
                mouse.position = _desktop_xy(
                    body["x1"] + (body["x2"] - body["x1"]) * i / 10,
                    body["y1"] + (body["y2"] - body["y1"]) * i / 10,
                )
                time.sleep(0.02)
        finally:
            mouse.release(Button.left)
    elif path == "/api/desktop/scroll":
        mouse.position = _desktop_xy(body.get("x", 0.5), body.get("y", 0.5))
        dy = max(-10, min(10, int(body.get("dy", 0))))
        mouse.scroll(0, dy)
    elif path == "/api/desktop/text":
        keyboard.type(str(body.get("text", ""))[:1000])
    elif path == "/api/desktop/key":
        name = str(body.get("key", "")).lower()
        if name not in DESKTOP_KEYS:
            raise ValueError("key not allowed")
        key = getattr(Key, name)
        keyboard.press(key)
        keyboard.release(key)
    elif path == "/api/desktop/hotkey":
        combo = tuple(str(k).lower() for k in body.get("keys", []))
        if combo not in DESKTOP_HOTKEYS:
            raise ValueError("hotkey not allowed")
        keys = [getattr(Key, k) if k in DESKTOP_KEYS else k for k in combo]
        for k in keys:
            keyboard.press(k)
        for k in reversed(keys):
            keyboard.release(k)
    else:
        raise ValueError("unknown desktop action")


# ---------------------------------------------------------------------------
# Web pages: device picker, phone, computer
# ---------------------------------------------------------------------------
PAGE_HOME = """<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Remote Loop</title><style>
body{margin:0;background:#111;color:#eee;font-family:sans-serif;padding:20px}
h1{font-size:26px;margin:6px 0 2px}p{color:#999;margin:0 0 18px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:14px;max-width:900px}
a.card{display:block;background:#1d1d1d;border:1px solid #444;border-radius:16px;padding:20px;color:#eee;text-decoration:none}
a.card:active{background:#0a84ff}.big{font-size:22px;font-weight:700;margin-bottom:6px}
small{color:#999;line-height:1.5}
</style></head><body>
<h1>Remote Loop</h1>
<p>Ek link, sab device. Konsa device chalana hai?</p>
<div class=grid id=grid>
<a class=card id=phone><div class=big>Android Phone</div>
<small>Live screen, tap, swipe, app, camera</small></a>
<a class=card id=computer><div class=big>__COMPUTER_NAME__</div>
<small>Is computer ki screen, mouse aur keyboard (__SYSTEM__)</small></a>
</div>
<p style="margin-top:18px"><small>Ye link jiske paas hoga wo phone aur computer dono chala sakta hai. Kisi ko mat bhejo.</small></p>
<script>
const T=new URLSearchParams(location.search).get('t')||'';
document.getElementById('phone').href='/phone?t='+T;
document.getElementById('computer').href='/computer?t='+T;
const others=__DEVICES_JSON__;
const grid=document.getElementById('grid');
others.forEach(d=>{const a=document.createElement('a');a.className='card';a.href=d.url;
 const b=document.createElement('div');b.className='big';b.textContent=d.name;
 const s=document.createElement('small');s.textContent='Dusra device, uske apne link par khulega';
 a.appendChild(b);a.appendChild(s);grid.appendChild(a);});
</script></body></html>"""

PAGE_COMPUTER = """<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Computer Remote</title><style>
body{margin:0;background:#111;color:#eee;font-family:sans-serif;padding:10px}
#scr{width:100%;max-height:calc(100dvh - 210px);object-fit:contain;border-radius:14px;border:3px solid #333;touch-action:none;cursor:pointer;background:#000}
button{background:#222;color:#eee;border:1px solid #444;border-radius:10px;padding:12px;font-size:16px;cursor:pointer}
button:active{background:#0a84ff}.row{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px}
.row button{flex:1;min-width:70px}
input{padding:12px;border-radius:10px;border:1px solid #444;background:#222;color:#eee;font-size:16px;flex:3;min-width:180px}
small{color:#888}a{color:#4da3ff}
</style></head><body>
<img id=scr alt="Live computer screen">
<div><small id=stat>Computer stream jud raha hai...</small>
<small> | <a id=home>Devices</a> | <a id=phone>Phone</a></small></div>
<div class=row>
<button onclick="key('esc')">Esc</button><button onclick="key('tab')">Tab</button>
<button onclick="key('enter')">Enter</button><button onclick="key('backspace')">Delete</button>
<button onclick="key('up')">Up</button><button onclick="key('down')">Down</button>
<button onclick="key('left')">Left</button><button onclick="key('right')">Right</button>
</div>
<div class=row>
<button onclick="hotkey(['ctrl','c'])">Copy</button>
<button onclick="hotkey(['ctrl','v'])">Paste</button>
<button onclick="hotkey(['ctrl','a'])">Select all</button>
<button onclick="hotkey(['alt','tab'])">Switch window</button>
<button onclick="scrollPage(3)">Scroll up</button>
<button onclick="scrollPage(-3)">Scroll down</button>
</div>
<div class=row><input id=txt placeholder="Type karo, phir bhejo">
<button onclick="sendText()">Type bhejo</button></div>
<small>Screen par tap = mouse click. Ghaseeto = drag. Long press / right click = right click. Mouse ghumao = cursor ghumega.</small>
<script>
const T=new URLSearchParams(location.search).get('t')||'';
const H={'X-Token':T,'Content-Type':'application/json'};
document.getElementById('home').href='/?t='+T;
document.getElementById('phone').href='/phone?t='+T;
async function post(p,b){await fetch(p,{method:'POST',headers:H,body:JSON.stringify(b||{})});}
function key(k){post('/api/desktop/key',{key:k});}
function hotkey(k){post('/api/desktop/hotkey',{keys:k});}
function scrollPage(dy){post('/api/desktop/scroll',{x:0.5,y:0.5,dy:dy});}
function sendText(){const v=document.getElementById('txt').value;if(v){post('/api/desktop/text',{text:v});document.getElementById('txt').value='';}}
const scr=document.getElementById('scr');
scr.src='/api/desktop/stream?t='+T;
scr.onerror=()=>{setTimeout(()=>{scr.src='/api/desktop/stream?t='+T+'&n='+Date.now();},1500);};
async function stat(){try{const r=await fetch('/api/desktop/stats?t='+T);const s=await r.json();
 document.getElementById('stat').textContent=s.ok?('Live '+s.w+'x'+s.h+' - '+s.fps+' fps'):('Stream waiting: '+(s.err||'desktop band hai'));}catch(e){}}
setInterval(stat,2000);stat();
function pos(e){const r=scr.getBoundingClientRect();
 const scale=Math.min(r.width/scr.naturalWidth,r.height/scr.naturalHeight);
 const w=scr.naturalWidth*scale,h=scr.naturalHeight*scale;
 const ox=r.left+(r.width-w)/2,oy=r.top+(r.height-h)/2;
 return {x:(e.clientX-ox)/w,y:(e.clientY-oy)/h};}
let down=null,lastMove=0;
scr.addEventListener('pointerdown',e=>{down={...pos(e),t:Date.now(),button:e.button};});
scr.addEventListener('pointermove',e=>{const now=Date.now();
 if(e.pointerType==='mouse'&&now-lastMove>80){lastMove=now;post('/api/desktop/move',pos(e));}});
scr.addEventListener('pointerup',e=>{if(!down)return;const p=pos(e);
 const dx=p.x-down.x,dy=p.y-down.y;
 if(Math.abs(dx)+Math.abs(dy)>0.03)post('/api/desktop/drag',{x1:down.x,y1:down.y,x2:p.x,y2:p.y});
 else post('/api/desktop/click',{x:p.x,y:p.y,button:down.button===2?'right':'left',double:false});
 down=null;});
scr.addEventListener('dblclick',e=>{const p=pos(e);post('/api/desktop/click',{x:p.x,y:p.y,button:'left',double:true});});
scr.addEventListener('contextmenu',e=>e.preventDefault());
scr.addEventListener('wheel',e=>{e.preventDefault();const p=pos(e);
 post('/api/desktop/scroll',{x:p.x,y:p.y,dy:e.deltaY<0?3:-3});},{passive:false});
document.getElementById('txt').addEventListener('keydown',e=>{if(e.key==='Enter')sendText();});
</script></body></html>"""

PAGE_PHONE = """<!doctype html><html><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>Phone Remote</title><style>
body{margin:0;background:#111;color:#eee;font-family:sans-serif;display:flex;flex-wrap:wrap;gap:10px;justify-content:center;padding:10px;padding-bottom:118px}
#scr{height:calc(100dvh - 132px);width:auto;max-width:96vw;border-radius:18px;border:3px solid #333;touch-action:none;cursor:pointer;background:#000}
#navbar{position:fixed;left:0;right:0;bottom:0;z-index:9999;display:flex;gap:8px;padding:10px 10px calc(10px + env(safe-area-inset-bottom));background:rgba(18,18,18,.98);border-top:2px solid #555;box-shadow:0 -4px 18px rgba(0,0,0,.7)}
#navbar button{flex:1;min-height:64px;padding:14px 2px;font-size:19px;font-weight:700;border-radius:14px;background:#2b2b2b;border:1px solid #666}
#navbar button.clear{background:#7a1f1f;border-color:#c05050}
#toast{position:fixed;left:50%;transform:translateX(-50%);bottom:104px;z-index:10000;background:#0a84ff;color:#fff;font-size:17px;font-weight:700;padding:12px 20px;border-radius:999px;display:none;white-space:nowrap}
.col{display:flex;flex-direction:column;gap:8px;width:min(92vw,320px)}
button{background:#222;color:#eee;border:1px solid #444;border-radius:10px;padding:12px;font-size:16px;cursor:pointer}
button:active{background:#0a84ff}
.row{display:flex;gap:8px}.row button{flex:1}
input{padding:12px;border-radius:10px;border:1px solid #444;background:#222;color:#eee;font-size:16px;width:100%;box-sizing:border-box}
#apps{overflow-y:auto;max-height:46vh;display:flex;flex-direction:column;gap:6px}
#apps button{text-align:left;padding:10px;font-size:15px}
small{color:#888}
</style></head><body>
<img id=scr alt="Live phone screen">
<small id=stat>Connecting to live stream...</small>
<div id=toast></div>
<nav id=navbar>
<button onclick="key(4)">&#9664;<br>Back</button>
<button onclick="key(3)">&#8962;<br>Home</button>
<button onclick="key(187)">&#9638;<br>Recent</button>
<button class=clear onclick="clearAll()">&#10005;<br>Clear all</button>
</nav>
<div class=col>
<div class=row><button onclick="key(26)">Power</button><button onclick="act('wake')">Wake</button><button onclick="key(66)">Enter</button></div>
<div class=row><button onclick="camOpen()">Open camera</button><button onclick="shutter()">Take photo</button></div>
<img id=photo style="width:100%;border-radius:12px;border:2px solid #333;display:none" alt="Latest photo">
<div class=row><button onclick="loadLatest()">Show latest photo</button><a id=dl style="flex:1"><button style="width:100%">Download photo</button></a></div>
<input id=txt placeholder="Type here, then send">
<div class=row><button onclick="sendText()">Send text</button><button onclick="key(67)">Delete</button></div>
<input id=q placeholder="Search apps or Google">
<div class=row><button onclick="google()">Google search</button></div>
<div id=apps></div>
<small>Tap the screen = tap the phone. Drag = swipe.</small>
<small><a id=home style="color:#4da3ff">Devices</a> | <a id=computer style="color:#4da3ff">Computer</a></small>
</div>
<script>
const T=new URLSearchParams(location.search).get('t')||'';
const H={'X-Token':T,'Content-Type':'application/json'};
document.getElementById('home').href='/?t='+T;
document.getElementById('computer').href='/computer?t='+T;
async function post(p,b){await fetch(p,{method:'POST',headers:H,body:JSON.stringify(b||{})});}
function key(c){post('/api/key',{code:c});}
function toast(m){const t=document.getElementById('toast');t.textContent=m;t.style.display='block';setTimeout(()=>t.style.display='none',2600);}
async function clearAll(){if(!confirm('Close all recent apps?'))return;toast('Closing apps...');
 try{const r=await fetch('/api/clearall',{method:'POST',headers:H,body:'{}'});const s=await r.json();
  toast(s.ok?'Done, apps closed':'Did not close, try again');}catch(e){toast('Did not close, try again');}}
function act(a){post('/api/'+a,{});}
function sendText(){const v=document.getElementById('txt').value;if(v){post('/api/text',{text:v});document.getElementById('txt').value='';}}
function google(){const v=document.getElementById('q').value;if(v)post('/api/search',{q:v});}
async function camOpen(){await post('/api/camera/open',{});}
async function shutter(){await post('/api/camera/shutter',{});setTimeout(loadLatest,3000);}
async function loadLatest(){try{const r=await fetch('/api/camera/latest?t='+T+'&n='+Date.now());
 if(r.ok){const b=await r.blob();const u=URL.createObjectURL(b);
  const im=document.getElementById('photo');im.src=u;im.style.display='block';
  const dl=document.getElementById('dl');dl.href='/api/camera/download?t='+T;dl.download='phone-photo.jpg';}}catch(e){}}
const scr=document.getElementById('scr');
scr.src='/api/stream?t='+T;
scr.onerror=()=>{setTimeout(()=>{scr.src='/api/stream?t='+T+'&n='+Date.now();},1500);};
async function stat(){try{const r=await fetch('/api/stats?t='+T);const s=await r.json();
 document.getElementById('stat').textContent=s.ok?('Live '+s.w+'x'+s.h+' - '+s.fps+' fps - frame '+s.age_ms+'ms old'):('Stream waiting: '+(s.err||'phone offline'));}catch(e){}}
setInterval(stat,2000);stat();
const img=document.getElementById('scr');let down=null;
function pos(e){const r=img.getBoundingClientRect();
 return {x:(e.clientX-r.left)/r.width,y:(e.clientY-r.top)/r.height};}
img.addEventListener('pointerdown',e=>{down={...pos(e),t:Date.now()};});
img.addEventListener('pointerup',e=>{if(!down)return;const p=pos(e);
 const dx=p.x-down.x,dy=p.y-down.y;
 if(Math.abs(dx)+Math.abs(dy)>0.04)post('/api/swipe',{x1:down.x,y1:down.y,x2:p.x,y2:p.y});
 else post('/api/tap',{x:p.x,y:p.y});
 down=null;});
async function loadApps(){const r=await fetch('/api/apps?t='+T);const apps=await r.json();
 const box=document.getElementById('apps');box.innerHTML='';
 apps.forEach(a=>{const b=document.createElement('button');
  b.textContent=a.name;b.dataset.s=(a.name+' '+a.pkg).toLowerCase();
  b.onclick=()=>post('/api/open',{pkg:a.pkg});box.appendChild(b);});}
loadApps();
document.getElementById('q').addEventListener('input',e=>{
 const v=e.target.value.toLowerCase();
 document.querySelectorAll('#apps button').forEach(b=>
  b.style.display=b.dataset.s.includes(v)?'':'none');});
document.getElementById('txt').addEventListener('keydown',e=>{if(e.key==='Enter')sendText();});
</script></body></html>"""

ALLOWED_KEYS = {3, 4, 24, 25, 26, 27, 66, 67, 82, 84, 187, 224, 223}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        if DEBUG:
            super().log_message(*args)

    def authed(self, q):
        t = self.headers.get("X-Token") or (q.get("t") or [""])[0]
        return bool(t) and secrets.compare_digest(t, TOKEN)

    def send_bytes(self, code, data, ctype):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(data)

    def serve_stream(self, state, cond):
        self.send_response(200)
        self.send_header(
            "Content-Type", "multipart/x-mixed-replace; boundary=frame"
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()
        with cond:
            state["clients"] += 1
        seq = -1
        try:
            while True:
                with cond:
                    if state["seq"] == seq:
                        cond.wait(timeout=5)
                    frame, seq = state["frame"], state["seq"]
                if not frame:
                    continue
                self.wfile.write(
                    b"--frame\r\nContent-Type: image/jpeg\r\n"
                    b"Content-Length: " + str(len(frame)).encode()
                    + b"\r\n\r\n" + frame + b"\r\n"
                )
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with cond:
                state["clients"] -= 1

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if not self.authed(q):
            return self.send_bytes(
                403,
                b"Token required. Open the private link with ?t=YOUR_TOKEN",
                "text/plain; charset=utf-8",
            )
        if u.path in ("/", "/index.html"):
            import html as html_mod

            page = (
                PAGE_HOME
                .replace("__COMPUTER_NAME__", html_mod.escape(COMPUTER_NAME))
                .replace("__SYSTEM__", html_mod.escape(platform.system()))
                .replace(
                    "__DEVICES_JSON__",
                    json.dumps(OTHER_DEVICES).replace("</", "<\\/"),
                )
            )
            return self.send_bytes(200, page.encode(), "text/html; charset=utf-8")
        if u.path == "/phone":
            return self.send_bytes(
                200, PAGE_PHONE.encode(), "text/html; charset=utf-8"
            )
        if u.path == "/computer":
            return self.send_bytes(
                200, PAGE_COMPUTER.encode(), "text/html; charset=utf-8"
            )
        if u.path == "/api/desktop/stats":
            with _desktop_cond:
                s = dict(_desktop)
            age = int((time.time() - s["t"]) * 1000) if s["t"] else -1
            return self.send_bytes(200, json.dumps({
                "ok": bool(s["frame"]) and ENABLE_DESKTOP,
                "enabled": ENABLE_DESKTOP, "fps": s["fps"],
                "w": s["w"], "h": s["h"], "age_ms": age,
                "clients": s["clients"],
                "err": s["err"] if ENABLE_DESKTOP else "desktop disabled (ENABLE_DESKTOP=0)",
                "computer": COMPUTER_NAME, "system": platform.system(),
            }).encode(), "application/json")
        if u.path == "/api/desktop/stream":
            return self.serve_stream(_desktop, _desktop_cond)
        if u.path == "/api/stats":
            with _stream_cond:
                s = dict(_stream)
            age = int((time.time() - s["t"]) * 1000) if s["t"] else -1
            return self.send_bytes(200, json.dumps({
                "ok": bool(s["frame"]), "fps": s["fps"], "kbps": s["kbps"],
                "w": s["w"], "h": s["h"], "age_ms": age,
                "clients": s["clients"], "err": s["err"],
                "pkts": s["pkts"], "decoded": s["decoded"],
                "enc_ms": s["enc_ms"], "bytes_in": s["bytes_in"],
                "bytes_out": s["bytes_out"],
            }).encode(), "application/json")
        if u.path == "/api/stream":
            return self.serve_stream(_stream, _stream_cond)
        if u.path in ("/api/camera/latest", "/api/camera/download"):
            with _lock:
                path, data = latest_photo()
            if not data:
                return self.send_bytes(404, b"no photo found", "text/plain")
            if u.path.endswith("download"):
                self.send_response(200)
                self.send_header("Content-Type", "image/jpeg")
                self.send_header("Content-Length", str(len(data)))
                self.send_header(
                    "Content-Disposition",
                    'attachment; filename="' + path.split("/")[-1] + '"',
                )
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)
                return
            return self.send_bytes(200, data, "image/jpeg")
        if u.path == "/api/apps":
            return self.send_bytes(
                200, json.dumps(app_list()).encode(), "application/json"
            )
        if u.path == "/api/status":
            ok = ensure()
            lvl = []
            if ok:
                r = adb("shell", "dumpsys", "battery", timeout=10)
                lvl = [
                    line.strip()
                    for line in r.stdout.decode(errors="ignore").splitlines()
                    if "level:" in line
                ]
            return self.send_bytes(
                200, json.dumps({"ok": ok, "battery": lvl}).encode(),
                "application/json",
            )
        return self.send_bytes(404, b"not found", "text/plain")

    def do_POST(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if not self.authed(q):
            return self.send_bytes(403, b"Token required", "text/plain")
        try:
            body = json.loads(
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                or b"{}"
            )
        except Exception:
            body = {}
        if u.path.startswith("/api/desktop/"):
            if not ENABLE_DESKTOP:
                return self.send_bytes(
                    403, b'{"ok":false,"error":"desktop disabled"}',
                    "application/json",
                )
            try:
                desktop_action(u.path, body)
            except Exception as e:
                return self.send_bytes(
                    500,
                    json.dumps({"ok": False, "error": str(e)[:200]}).encode(),
                    "application/json",
                )
            return self.send_bytes(200, b'{"ok":true}', "application/json")
        w, h = screen_size()
        try:
            if u.path == "/api/tap":
                adb("shell", "input", "tap",
                    str(int(clamp01(body["x"]) * w)),
                    str(int(clamp01(body["y"]) * h)))
            elif u.path == "/api/swipe":
                adb("shell", "input", "swipe",
                    str(int(clamp01(body["x1"]) * w)),
                    str(int(clamp01(body["y1"]) * h)),
                    str(int(clamp01(body["x2"]) * w)),
                    str(int(clamp01(body["y2"]) * h)), "300")
            elif u.path == "/api/key":
                code = int(body["code"])
                if code not in ALLOWED_KEYS:
                    return self.send_bytes(
                        400, b'{"ok":false,"error":"key not allowed"}',
                        "application/json",
                    )
                adb("shell", "input", "keyevent", str(code))
            elif u.path == "/api/text":
                txt = str(body.get("text", ""))[:500]
                encoded = txt.replace("\\", "\\\\").replace(" ", "%s")
                adb("shell", f"input text {shlex.quote(encoded)}")
            elif u.path == "/api/open":
                pkg = str(body.get("pkg", ""))
                if re.fullmatch(r"[A-Za-z0-9._]+", pkg):
                    adb("shell", "monkey", "-p", pkg, "-c",
                        "android.intent.category.LAUNCHER", "1", timeout=25)
            elif u.path == "/api/search":
                query = quote(str(body.get("q", ""))[:200])
                url = f"https://www.google.com/search?q={query}"
                adb("shell",
                    "am start -a android.intent.action.VIEW -d "
                    + shlex.quote(url),
                    timeout=25)
            elif u.path == "/api/camera/open":
                wake_phone()
                time.sleep(0.5)
                opened = False
                if CAMERA_PACKAGE and re.fullmatch(
                    r"[A-Za-z0-9._]+", CAMERA_PACKAGE
                ):
                    r = adb("shell", "monkey", "-p", CAMERA_PACKAGE, "-c",
                            "android.intent.category.LAUNCHER", "1",
                            timeout=25)
                    opened = b"No activities" not in (r.stdout + r.stderr)
                if not opened:
                    adb("shell", "am", "start", "-a",
                        "android.media.action.STILL_IMAGE_CAMERA", timeout=25)
            elif u.path == "/api/camera/shutter":
                # Tap where the shutter button usually is. Adjust with
                # SHUTTER_X / SHUTTER_Y if your camera app differs.
                adb("shell", "input", "tap",
                    str(int(SHUTTER_X * w)), str(int(SHUTTER_Y * h)))
            elif u.path == "/api/clearall":
                with _lock:
                    res = clear_all_apps()
                return self.send_bytes(
                    200, json.dumps(res).encode(), "application/json"
                )
            elif u.path == "/api/wake":
                wake_phone()
            else:
                return self.send_bytes(404, b"not found", "text/plain")
        except Exception as e:
            return self.send_bytes(
                500,
                json.dumps({"ok": False, "error": str(e)[:200]}).encode(),
                "application/json",
            )
        return self.send_bytes(200, b'{"ok":true}', "application/json")


if __name__ == "__main__":
    ensure()
    threading.Thread(target=_stream_loop, daemon=True).start()
    if ENABLE_DESKTOP:
        threading.Thread(target=_desktop_loop, daemon=True).start()
    print(f"Remote Loop on http://{HOST}:{PORT}/?t=<your-token>")
    print("Token file:", TOKEN_FILE)
    print("Anyone with the full link can control the phone and this "
          "computer. Keep it private.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
