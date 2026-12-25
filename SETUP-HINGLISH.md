# Phone Remote Browser: Remote Loop Hinglish Setup

AnyDesk jaisa system apne device ke liye, ek private browser link se.
Har machine par ek baar setup karo, phir har device har device ko
chala sakega:

- **Phone se computer:** phone par link kholo, Linux, Windows ya Mac
  ki screen, mouse aur keyboard chalao.
- **Computer se phone:** laptop par link kholo, Android phone chalao:
  live screen, tap, swipe, app, camera, photo download.
- **Phone se phone:** ek phone par link kholo, dusra Android phone chalao.
- **Linux se sab, sab se Linux:** wahi link device chunne wala page
  kholega: Android Phone, Ye Computer, aur tumhari dusri machinein.

> **Sabse zaroori baat:** jiske paas tumhara link hoga, wo poora phone
> AUR computer chala sakta hai. Link ko password ki tarah rakho.
> Kisi ko mat bhejo.

## Poora loop: konsa device kisko chalayega?

Link kholne wala device koi bhi ho sakta hai. Jis device ko chalana
hai, us par ek baar server setup karna hoga.

| Link kholne wala \ Chalane wala | Android phone | Linux computer | Windows computer | Mac | iPhone |
|---|---|---|---|---|---|
| Android phone browser | Haan | Haan | Haan | Haan | Nahi |
| iPhone Safari | Haan | Haan | Haan | Haan | Nahi |
| Windows / Linux / Mac browser | Haan | Haan | Haan | Haan | Nahi |
| Tablet browser | Haan | Haan | Haan | Haan | Nahi |

Sirf ek "Nahi" hai: iPhone ko control karna. Apple kisi bhi app ya
website ko iPhone ki screen aur tap apne haath me nahi deta. iPhone se
baaki sab device aaram se chalenge.

Har host ka setup:

| Host | Setup |
|---|---|
| Android phone | Us phone me koi app nahi. Server wali machine ADB se judegi (neeche wale step), ya dusra Android phone Termux me server chalayega. |
| Linux computer | `./setup.sh`, phir `./run.sh`. Login par X11 session chuno (jaise "Ubuntu on Xorg"); Wayland screen aur input rok deta hai. |
| Windows computer | PowerShell me `setup.ps1`, phir `run.ps1`. |
| Mac | `./setup.sh`, phir `./run.sh`. System Settings > Privacy & Security me Screen Recording aur Accessibility permission do. |
| Android phone hi server (phone-to-phone, bina computer) | Termux lagao, phir `./setup-termux.sh` aur `./run-termux.sh`. Stream dheema hoga, lagbhag 2-5 fps, tap aur app chalenge. |
| VPS | Linux wala setup. VPS par asli desktop nahi hota, wo phone wala hissa aur hub link sambhalega. |

Ek link ko sabka hub banana hai to: har computer par server chalao,
har ek ko Tailscale se bahar kholo (Step 7), phir `.env` me `DEVICES`
me dusri machinein likh do. Device chunne wale page par sab dikhenge.

## Kya kya chahiye

1. Android phone, Android 11 ya usse naya best hai.
2. Ek computer ya VPS jo chalu rahe: Linux, macOS ya Windows, Python 3.10+.
3. Us computer par `adb`.
4. Phone computer se juda ho: same Wi-Fi, USB cable, ya dono par
   Tailscale. Kahin se bhi chalana hai to Tailscale best hai.

## Step 1: Phone me debugging ON karo

1. **Settings > About phone** me **Build number** par 7 baar tap karo.
2. **Settings > System > Developer options** kholo.
3. **USB debugging** ON karo.
4. Wireless ke liye **Wireless debugging** ON karke kholo, phir
   **Pair device with pairing code** dabao. Waha IP, port aur 6-digit
   code dikhega. Wo screen khuli rakho.

## Step 2: Computer par adb lagao

- Ubuntu / Debian: `sudo apt install adb python3 python3-venv`
- macOS: `brew install android-platform-tools python3`
- Windows: [python.org](https://www.python.org/downloads/) se Python
  3.12 lagao aur **Add python.exe to PATH** par tick karo.
  [platform-tools](https://developer.android.com/tools/releases/platform-tools)
  download karke unzip karo, jaise `C:\platform-tools`, aur ya to us
  folder ko PATH me dalo ya `.env` me
  `ADB_BIN=C:\platform-tools\adb.exe` likho.

## Step 3: Phone ko ADB se jodo

```bash
adb pair PHONE_IP:PAIRING_PORT      # phir 6-digit code dalo
adb connect PHONE_IP:CONNECT_PORT   # Wireless debugging screen wala port
adb devices                         # phone ke aage "device" likha aana chahiye
```

Dhyan do:

- Pair wala port aur connect wala port alag hote hain. Pair ek baar,
  connect dusre port se.
- Phone restart ho ya wireless debugging band-chalu ho to connect port
  badal jata hai. Stream ruk jaye to phone par naya port dekho aur
  `.env` me `PHONE_ADB` badal do.
- Tailscale use kar rahe ho to phone aur computer dono par Tailscale
  lagao, same account se login karo, aur Wi-Fi IP ki jagah phone ka
  Tailscale IP (`100.x.y.z:PORT`) use karo. IP pakka rehta hai, sirf
  port badal sakta hai.
- USB se bhi chalega: cable lagao, phone par "Allow USB debugging"
  accept karo, aur `PHONE_ADB` khali chhod do.

## Step 4: Project setup karo

Linux / macOS:

```bash
git clone <is-repo-ka-link>
cd phone-remote-browser
./setup.sh
```

Windows (PowerShell):

```powershell
git clone <is-repo-ka-link>
cd phone-remote-browser
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

Git nahi hai to project ki ZIP download karke unzip karo aur usi folder
me yehi setup command chalao.

Setup Python ka mahaul banayega, zaroori cheezein lagayega, official
scrcpy-server download karke check karega, tumhara private token
banayega aur `.env` file taiyaar karega.

## Step 5: Phone ka address batao

`.env` file kholkar ye line sahi karo:

```bash
PHONE_ADB=100.x.y.z:PORT
```

## Step 6: Chalao

Linux / macOS: `./run.sh`

Windows (PowerShell):
`powershell -ExecutionPolicy Bypass -File .\run.ps1`

Tumhara private link print hoga, kuch aisa:

```
http://127.0.0.1:8917/?t=TUMHARA_SECRET_TOKEN
```

Pehle usi computer ke browser me kholo. Phone ki live screen dikhni
chahiye. Screen par tap karo, Back / Home dabao, koi app kholo.

## Step 7: Kahin se bhi kholo, ek rasta chuno

Ye command Linux, macOS aur Windows (PowerShell) teeno par ek jaise
chalenge, bas server wali machine par Tailscale ya cloudflared laga ho.
Iske baad link kisi bhi device se kholo: iPhone, Android phone, tablet
ya laptop.

**Rasta A: Tailscale Serve, private, sabse sahi.**
Sirf tumhare Tailscale account wale device khol sakte hain.

```bash
tailscale serve --bg 8917
tailscale serve status
```

Jo `https://...ts.net/?t=...` link mile, wahi use karo.

**Rasta B: Tailscale Funnel, public link.**
Jiske paas poora link hoga wo phone chala sakega. Samajh kar hi use karo.

```bash
tailscale funnel --bg 8917
tailscale funnel status
```

**Rasta C: Cloudflare Tunnel.**

```bash
cloudflared tunnel --url http://127.0.0.1:8917
```

Router se seedha port mat kholo. Bina HTTPS ke public server par
`HOST=0.0.0.0` mat karo, token khule me jayega.

## Step 8: 24 ghante chalana hai to (sirf Linux)

[examples/phone-remote.service](examples/phone-remote.service) me path
aur user sahi karke:

```bash
sudo cp examples/phone-remote.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now phone-remote
```

## Dikkat aaye to

- **"Token required"**: link me `?t=...` wala hissa gayab hai ya token
  badal gaya hai. `./run.sh` wala poora link copy karo.
- **Screen kaali hai**: `adb devices` chalao. `unauthorized` aaye to
  phone par permission accept karo. Kuch na aaye to aksar wireless
  debugging ka port badal gaya hota hai, naya port jodo aur `.env`
  badlo.
- **Stream dheema hai**: `.env` me `MAX_SIZE=540` ya
  `JPEG_QUALITY=32` karo. Ruki hui screen par fps kam dikhna normal hai.
- **Tap galat jagah lagta hai**: `SCREEN_W` aur `SCREEN_H` me phone ki
  asli resolution dalo. `adb shell wm size` se pata chalegi.
- **Camera galat khulta hai ya photo nahi khichta**: `CAMERA_PACKAGE`
  me apne camera app ka package dalo, `SHUTTER_X` / `SHUTTER_Y` shutter
  button ki jagah ke hisaab se badlo.
- **Link kisi ko chala gaya**: token file
  (`~/.phone-remote-token`) delete karke server dobara chalao. Purana
  link turant band ho jayega, naya link milega.

## Sach wali seema

- Ye ADB control hai, root nahi. PIN, pattern ya fingerprint wala lock
  isse nahi khulega, banking app screen rok sakte hain. Ye Android ki
  suraksha hai, ye project use todta nahi.
- Phone ya computer ki awaaz nahi aayegi.
- iPhone sirf link khol sakta hai, control nahi hoga. Apple ye sabke liye band rakhta hai.
- Linux computer chalane ke liye X11 session chahiye. Wayland par desktop stream aur input rukega, phone wala hissa chalega.
- Termux phone-to-phone stream dheema hai, lagbhag 2-5 fps. Fast stream ke liye computer ya VPS server chalaye.
- Computer chalu rehna chahiye aur phone tak pahuchna chahiye.

Sirf apne device par use karo.
