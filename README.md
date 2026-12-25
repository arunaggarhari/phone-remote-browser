# Phone Remote Browser: Remote Loop

AnyDesk-style remote access for your own devices, through one private
browser link. Setup once on each machine, then every device can reach
every other device:

- **Phone to computer:** open the link on your phone, control your
  Linux, Windows or Mac desktop: live screen, mouse, keyboard.
- **Computer to phone:** open the link on a laptop, control your
  Android phone: live screen, tap, swipe, apps, camera, photo download.
- **Phone to phone:** open the link on one phone, control the other
  Android phone.
- **Linux to everything, everything to Linux:** the same link shows a
  device picker: Android Phone, This Computer, and your other machines.

> **Security first:** anyone who has your link has full control of your
> phone AND your computer. Treat the link like a password. Never share
> it, never post it, and only use it on your own devices.

Hinglish me setup chahiye to [SETUP-HINGLISH.md](SETUP-HINGLISH.md) dekho.

## How it works

```
Any browser (iPhone / Android / tablet / laptop)
        |
        | private HTTPS link (secret token)
        v
Python server on a computer, VPS, or Android phone (Termux)
        |-- ADB (USB / Wi-Fi / Tailscale) --> Android phone
        |-- screen + mouse + keyboard -----> this computer's desktop
        `-- DEVICES list -------------------> your other machines
```

- Phone screen: `scrcpy-server` sends H.264, the server decodes it with
  PyAV and serves MJPEG, so it plays in every browser, including iPhone
  Safari. Without PyAV (Termux) it falls back to slower `adb screencap`.
- Computer screen: captured with `mss`, mouse and keyboard sent with
  `pynput`, same MJPEG stream in the same link.
- Every route requires a secret token. The server binds to `127.0.0.1`
  by default; you expose it only through a private tunnel (below).

## The full loop: who can control whom?

Viewer = the device where you open the link. Host = the device being
controlled. Install the server on each host once.

| Viewer \ Host | Android phone | Linux computer | Windows computer | Mac | iPhone |
|---|---|---|---|---|---|
| Android phone browser | Yes | Yes | Yes | Yes | No |
| iPhone Safari | Yes | Yes | Yes | Yes | No |
| Windows / Linux / Mac browser | Yes | Yes | Yes | Yes | No |
| Tablet browser | Yes | Yes | Yes | Yes | No |

The only "No" is controlling an iPhone. Apple does not allow any app or
website to take over an iPhone screen and taps, for anyone. An iPhone
works perfectly as the viewer for everything else.

Host setup per device:

| Host | Setup |
|---|---|
| Android phone | No app on that phone. A server machine reaches it over ADB (steps below), or another Android phone runs the server in Termux. |
| Linux computer | `./setup.sh`, then `./run.sh`. Use an X11 session (for example "Ubuntu on Xorg" at login); Wayland blocks global screen capture and input by design. |
| Windows computer | `setup.ps1`, then `run.ps1` in PowerShell. |
| Mac | `./setup.sh`, then `./run.sh`. Grant Screen Recording and Accessibility permission to your terminal or Python in System Settings > Privacy & Security. |
| Android phone as server (phone-to-phone, no computer) | Install Termux, then `./setup-termux.sh` and `./run-termux.sh`. Slower stream (about 2-5 fps), tap and apps still work. |
| VPS | Linux setup. A VPS has no real desktop, so it mainly hosts the phone side and the hub link. |

To make one link the hub for all your machines: run the server on each
computer, expose each with Tailscale (Step 7), then list the others in
`DEVICES` in `.env`. The device picker page will show them all.

## What you need

1. An Android phone (Android 11 or newer recommended for wireless ADB).
2. A computer or VPS that stays on: Linux, macOS or Windows, Python 3.10+.
3. `adb` on that computer.
4. The phone reachable from that computer: same Wi-Fi, USB cable, or both
   on the same [Tailscale](https://tailscale.com) network (best for
   access from anywhere).
5. Optional: `heif-convert` (package `libheif-examples`) if your phone
   saves camera photos as HEIC.

## Step-by-step setup

### Step 1: Turn on debugging on the phone

1. Open **Settings > About phone** and tap **Build number** 7 times.
   Developer options are now unlocked.
2. Open **Settings > System > Developer options**.
3. Turn on **USB debugging**.
4. For wireless: turn on **Wireless debugging**, open it, and tap
   **Pair device with pairing code**. Keep that screen open; it shows an
   IP address, a port and a 6-digit code.

### Step 2: Install adb on the computer

- Ubuntu / Debian: `sudo apt install adb python3 python3-venv`
- macOS: `brew install android-platform-tools python3`
- Windows: install Python 3.12 from
  [python.org](https://www.python.org/downloads/) and tick
  **Add python.exe to PATH**. Download
  [platform-tools](https://developer.android.com/tools/releases/platform-tools),
  unzip it (for example to `C:\platform-tools`), and either add that
  folder to PATH or set `ADB_BIN=C:\platform-tools\adb.exe` in `.env`.

### Step 3: Connect the phone over ADB

Wireless (Android 11+), using the pairing screen from Step 1:

```bash
adb pair PHONE_IP:PAIRING_PORT      # then type the 6-digit code
adb connect PHONE_IP:CONNECT_PORT   # port shown on the Wireless debugging screen
adb devices                         # your phone must say "device", not "unauthorized"
```

Notes that save hours:

- The pairing port and the connect port are different. Pair once, then
  connect with the other port.
- The connect port changes after a reboot or when wireless debugging is
  toggled off and on. If the stream stops, check the new port on the
  phone and update `PHONE_ADB` in `.env`.
- Using Tailscale? Install Tailscale on the phone and the computer, sign
  in to the same account, and use the phone's Tailscale IP
  (`100.x.y.z:PORT`) instead of the Wi-Fi IP. The IP stays stable; only
  the ADB port can change.
- USB also works: plug in, accept the "Allow USB debugging" prompt, and
  leave `PHONE_ADB` empty.

### Step 4: Download and set up this project

Linux / macOS:

```bash
git clone <this-repo-url>
cd phone-remote-browser
./setup.sh
```

Windows (PowerShell):

```powershell
git clone <this-repo-url>
cd phone-remote-browser
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

No Git? Download the ZIP of this project, unzip it, and run the same
setup command inside the folder.

The setup script creates a Python virtual environment, installs `av` and
`Pillow`, downloads the official `scrcpy-server` v3.3.4 from Genymobile
and verifies its SHA-256, creates your private token, and writes a
starter `.env` file.

### Step 5: Tell it where your phone is

Edit `.env`:

```bash
PHONE_ADB=100.x.y.z:PORT    # or 192.168.1.50:5555, or empty for USB
```

### Step 6: Run it

Linux / macOS: `./run.sh`

Windows (PowerShell):
`powershell -ExecutionPolicy Bypass -File .\run.ps1`

It prints your private link, like:

```
http://127.0.0.1:8917/?t=YOUR_SECRET_TOKEN
```

Open it in a browser on the same computer first. You should see the live
phone screen. Tap the screen, try Back / Home, open an app.

### Step 7: Open it from anywhere (pick one)

These commands work the same on Linux, macOS and Windows (PowerShell)
once Tailscale or cloudflared is installed on the server machine. After
this step, open the link from any device: iPhone, Android phone, tablet
or laptop.

**Option A: Tailscale Serve, private, recommended.**
Only devices signed in to your Tailscale account can open it.

```bash
tailscale serve --bg 8917
tailscale serve status
```

Open the `https://your-machine.your-tailnet.ts.net/?t=YOUR_SECRET_TOKEN`
link it shows.

**Option B: Tailscale Funnel, public link plus token.**
Anyone with the full link can control the phone and the computer.
Only use this if you
understand that.

```bash
tailscale funnel --bg 8917
tailscale funnel status
```

**Option C: Cloudflare Tunnel.**

```bash
cloudflared tunnel --url http://127.0.0.1:8917
```

Quick tunnels get a temporary random URL. For a permanent address, create
a named tunnel in your Cloudflare account.

Do not port-forward the raw port from your router, and do not set
`HOST=0.0.0.0` on a public server without HTTPS in front of it. The token
would travel in plain text.

### Step 8 (optional, Linux only): Run it 24/7 with systemd

Copy [examples/phone-remote.service](examples/phone-remote.service),
adjust the paths and user, then:

```bash
sudo cp examples/phone-remote.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now phone-remote
systemctl status phone-remote
```

## Configuration

All settings are environment variables, usually in `.env`.
See [.env.example](.env.example) for the full list. The useful ones:

| Variable | Default | Meaning |
|---|---|---|
| `PHONE_ADB` | empty (USB) | `IP:PORT` of the phone, or USB serial |
| `HOST` / `PORT` | `127.0.0.1` / `8917` | Where the server listens |
| `TOKEN` / `TOKEN_FILE` | auto-generated | Your secret link token |
| `MAX_SIZE` | `720` | Stream height cap; lower = faster, less data |
| `MAX_FPS` | `30` | Stream frame rate cap |
| `JPEG_QUALITY` | `42` | Frame quality; lower = faster |
| `CAMERA_PACKAGE` | empty | Your camera app package, e.g. `com.oplus.camera` |
| `SHUTTER_X` / `SHUTTER_Y` | `0.5` / `0.86` | Where the shutter button is, 0 to 1 |
| `PROTECTED_PACKAGES` | launcher, Tailscale, Termux | Apps "Clear all" must never close |
| `SCREEN_W` / `SCREEN_H` | auto-detected | Override if tap positions are off |
| `ENABLE_DESKTOP` | `1` | `0` = phone only, this computer cannot be controlled |
| `DEVICES` | empty | Other machines for the picker: `Name=link,Name2=link2` |
| `STREAM_MODE` | `auto` | `scrcpy` fast, `screencap` slow fallback (Termux) |

To rotate a leaked token: delete the token file
(`~/.phone-remote-token` by default), restart the server, and use the new
link. The old link stops working immediately.

## Troubleshooting

- **"Token required"**: the link is missing `?t=...`, or the token
  changed. Copy the full link printed by `./run.sh`.
- **Black screen / "phone not reachable over ADB"**: run `adb devices`.
  `unauthorized` means accept the prompt on the phone. `offline` or an
  empty list usually means the wireless debugging port changed; reconnect
  with the new port and update `.env`.
- **Stream is slow**: lower `MAX_SIZE` to `540` or `JPEG_QUALITY` to
  `32`. A still screen naturally shows fewer fps; motion is the real test.
- **Taps land in the wrong place**: set `SCREEN_W` and `SCREEN_H` to your
  phone's real resolution (`adb shell wm size`).
- **Camera opens the wrong app or photo does not click**: set
  `CAMERA_PACKAGE` to your camera app and adjust `SHUTTER_X` /
  `SHUTTER_Y` to where its shutter button sits.
- **Latest photo does not show**: your phone may save HEIC. Install
  `libheif-examples` so `heif-convert` can turn it into JPEG.
- **"Clear all" closed something it should not**: add that app's package
  name to `PROTECTED_PACKAGES`.

## Limitations, honestly

- This is ADB control, not root. A locked phone with a PIN, pattern or
  fingerprint cannot be unlocked through it, and banking apps may block
  screenshots. That is Android protecting you; this project does not
  bypass it.
- There is no sound from the phone or the computer.
- The server machine must stay on and able to reach the phone.
- An iPhone can be a viewer, never a host. Apple blocks full remote
  control of iPhones for every app, including this one.
- Linux desktop control needs an X11 session. On Wayland the desktop
  stream and input are blocked by the system; the phone side still works.
- Termux phone-to-phone streaming is slow (about 2-5 fps). For a fast
  stream, let a computer or VPS run the server.

## Credits and license

- Screen streaming uses [scrcpy](https://github.com/Genymobile/scrcpy)
  by Genymobile, Apache License 2.0. `setup.sh` downloads the unmodified
  official `scrcpy-server` v3.3.4 release.
- Video decoding: [PyAV](https://pyav.org). Images:
  [Pillow](https://python-pillow.org).
- This project: MIT License, see [LICENSE](LICENSE).

Only use this on devices you own.
