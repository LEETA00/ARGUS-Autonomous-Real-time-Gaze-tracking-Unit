<p align="center">
  <img src="docs/banner.svg" alt="ARGUS - Autonomous Real-time Gaze-tracking Unit" width="100%">
</p>

<p align="center">
  <img src="https://img.shields.io/badge/ESP32--CAM-AI--Thinker-00e5ff?style=for-the-badge" alt="ESP32-CAM">
  <img src="https://img.shields.io/badge/OpenCV-YuNet-5C3EE8?style=for-the-badge&logo=opencv&logoColor=white" alt="OpenCV">
  <img src="https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Arduino-ESP32-00979D?style=for-the-badge&logo=arduino&logoColor=white" alt="Arduino">
  <img src="https://img.shields.io/badge/license-MIT-green?style=for-the-badge" alt="MIT">
</p>

<h3 align="center">A camera that refuses to lose sight of your face. 👁️</h3>

<p align="center">
  <img src="docs/demo-rig.gif" height="320" alt="Pan/tilt rig following a face">
  &nbsp;&nbsp;
  <img src="docs/demo-hud.gif" height="320" alt="ARGUS HUD locking onto a face">
</p>
<p align="center"><sub>Left: the pan/tilt rig following my face. Right: the tracking HUD. Full videos are in <a href="media/">media/</a>.</sub></p>

---

## What is ARGUS?

ARGUS is a low-cost, **autonomous face-tracking pan/tilt camera** built from two ESP32 boards, two hobby servos and a laptop.

The ESP32-CAM streams video over WiFi. A Python program on the laptop finds your face, draws a sci-fi targeting HUD, works out how far your face is from the centre of the frame, and fires that error over UDP to a second ESP32 that steers the pan and tilt servos until you are centred. Move left, the camera follows. Walk around, it keeps up.

Named after **Argus Panoptes**, the hundred-eyed giant of Greek myth who never stopped watching.

## Features

- 🎯 **Real-time face tracking** with OpenCV's YuNet detector (accurate, fast, tracks eye / nose / mouth landmarks). Falls back to Haar cascades if the model can't be downloaded.
- 🕹️ **Closed-loop pan/tilt control**: proportional controller with dead-zone, step limiting and angle limits so the servos stay calm and safe.
- 🖥️ **Custom HUD**: corner-bracket lock box, spinning reticle, live error X/Y, status (`SCANNING` / `LOCKED` / `ON TARGET` / `HOLD`), error bars and direction hints.
- ⚡ **Low-latency stream reader**: a background thread always keeps only the newest frame so the picture never queues up behind itself.
- 🎛️ **Live camera control from the keyboard**: resolution, JPEG quality, brightness, contrast, flip, mirror, flash LED, screenshots.
- 🧪 **Easy to extend**: the tracker outputs a normalized error from `-1` to `+1`, so you can plug in anything that moves.

<p align="center"><img src="docs/hud-on-target.jpg" height="300" alt="ARGUS HUD in ON TARGET state"></p>
<p align="center"><sub>Face centred in the dead-zone: status flips to <code>ON TARGET</code>.</sub></p>

## How it works

```mermaid
flowchart LR
    CAM["📷 ESP32-CAM<br/>MJPEG stream :81"] -- "WiFi video" --> PC["💻 Laptop<br/>OpenCV + YuNet<br/>HUD + control"]
    PC -- "UDP :4210<br/>'ex,ey'" --> MCU["🧠 ESP32<br/>pan/tilt controller"]
    MCU -- "PWM GPIO18" --> PAN["⚙️ Pan servo"]
    MCU -- "PWM GPIO19" --> TILT["⚙️ Tilt servo"]
    PAN -. "camera sits on the bracket" .-> CAM
    TILT -.-> CAM
```

1. **See**: the ESP32-CAM serves a live MJPEG stream.
2. **Think**: the laptop detects the face and computes the error `ex, ey` (−1 = far left/top, 0 = centred, +1 = far right/bottom).
3. **Act**: the pan/tilt ESP32 nudges each servo a few degrees toward the target on every packet. Because the camera rides on the servos, this is a closed loop: the error shrinks as the camera turns.

## Hardware

| Part | Notes |
|---|---|
| ESP32-CAM (AI-Thinker) + MB programmer base | video source |
| ESP32 DevKit (ESP32 Dev Module) | servo controller |
| 2 × micro servos (SG90 class) | pan and tilt |
| Pan/tilt bracket | camera mounts on the tilt servo |
| 5 V supply (2 A recommended) | servos + boards; common ground |
| Breadboard + jumper wires | |
| Laptop with Python 3.12 | runs detection |

<p align="center"><img src="docs/hardware-rig.jpg" width="85%" alt="The ARGUS hardware rig"></p>

### Wiring

| From | To |
|---|---|
| Pan servo signal | ESP32 `GPIO18` |
| Tilt servo signal | ESP32 `GPIO19` |
| Servo red wires | 5 V |
| Servo brown/black wires | GND (shared with the ESP32 and ESP32-CAM) |
| ESP32-CAM `5V` / `GND` | 5 V / GND (a good supply: the camera pulls current spikes) |

The two ESP32 boards do not talk to each other directly. They only share the same WiFi network as the laptop.

> 💡 Powering servos from a laptop USB port can brown out the boards. Use a proper 5 V supply and join all grounds. A 470–1000 µF capacitor across the servo power helps.

## Quick start

### 1. Flash the ESP32-CAM  (`firmware/esp32_cam/`)
1. In Arduino IDE open **File → Examples → ESP32 → Camera → CameraWebServer**.
2. Replace the main tab with `firmware/esp32_cam/esp32_cam.ino`, and in `board_config.h` leave **only** `#define CAMERA_MODEL_AI_THINKER` active.
3. Set your WiFi name and password. Board `AI Thinker ESP32-CAM`, **PSRAM: Enabled**, Partition `Huge APP`.
4. Upload (GPIO0 to GND while flashing, then remove it and press RST). Serial Monitor at 115200 prints the **camera IP**.

### 2. Flash the pan/tilt ESP32  (`firmware/esp32_pan_tilt/`)
1. Install the **ESP32Servo** library (Library Manager).
2. Open `esp32_pan_tilt.ino`, set your WiFi name and password, board `ESP32 Dev Module`, upload.
3. Serial Monitor prints its **IP address**. 

Both boards must be on the **same 2.4 GHz** network as your laptop.

### 3. Run ARGUS on the laptop  (`python/`)
```bash
pip install -r requirements.txt
```
Edit the two IPs at the top of `face_tracker.py`:
```python
CAM_IP   = "192.168.x.x"   # ESP32-CAM  (numbers only, no http://)
ESP32_IP = "192.168.x.x"   # pan/tilt ESP32
```
```bash
python face_tracker.py
```
The first run downloads the small YuNet face model (needs internet once). Look at the lens and the servos follow you.

## Controls

| Key | Action | Key | Action |
|---|---|---|---|
| `q` | quit | `t` | tracking on/off |
| `v` | servo output on/off | `h` | show/hide help |
| `[` `]` | resolution down/up | `-` `=` | JPEG quality |
| `b` `B` | brightness −/+ | `c` `C` | contrast −/+ |
| `f` | vertical flip | `m` | mirror |
| `r` | rotate 180° (local) | `l` | flash LED |
| `s` | save screenshot | | |

## Tuning (in `esp32_pan_tilt.ino`)

| Setting | What it does |
|---|---|
| `PAN_DIR`, `TILT_DIR` | set to `1` or `-1` if the camera moves *away* from your face |
| `KP_PAN`, `KP_TILT` | responsiveness; lower to stop oscillation, raise to follow faster |
| `MAX_STEP` | max degrees per update |
| `DEADZONE` | ignore tiny errors so the camera doesn't jitter |
| `PAN_MIN/MAX`, `TILT_MIN/MAX` | protect your bracket from over-travel |

## Troubleshooting (things I actually hit while building this)

| Symptom | Fix |
|---|---|
| `Camera probe failed with error 0x106` | PSRAM disabled or wrong camera model. Set **PSRAM: Enabled** and make `CAMERA_MODEL_AI_THINKER` the only active model in `board_config.h`. |
| `Port missing in uri` in Python | The IP line contains `http://` or `x`. Use numbers only: `"192.168.43.57"`. |
| `mediapipe` DLL load failed on Windows | ARGUS uses OpenCV's YuNet instead, so no mediapipe is needed. |
| Camera moves the **opposite** way | Flip `PAN_DIR` / `TILT_DIR`. |
| Video lags a second or two | Usually the WiFi. A phone hotspot is the worst case. Press `[` for lower resolution, `-` for lower quality, keep the boards close to the router, or use a real router. Also make sure the CAM has a solid 5 V. |
| Servo twitches then does nothing | Check the shared GND and that `ESP32_IP` is the pan/tilt board's IP, not the camera's. |

## Repo layout

```
argus-autonomous-face-tracker/
├── python/               laptop tracker + HUD (face_tracker.py)
├── firmware/
│   ├── esp32_cam/        ESP32-CAM video server
│   └── esp32_pan_tilt/   servo controller (UDP listener)
├── docs/                 banner, photos, GIFs
└── media/                demo videos
```

## Roadmap

- [ ] PID control (add I and D terms) for smoother, faster lock
- [ ] Predictive tracking so the camera leads fast movement
- [ ] Multi-face selection / face recognition ("track only me")
- [ ] On-board detection so the laptop isn't needed
- [ ] 3D-printed pan/tilt mount

## Credits

- [OpenCV](https://opencv.org/) and the [OpenCV Zoo](https://github.com/opencv/opencv_zoo) YuNet face detector
- Espressif Arduino-ESP32 and the CameraWebServer example
- [ESP32Servo](https://github.com/madhephaestus/ESP32Servo)

## Author

Built by **Yusuff Abdulazeez Olamilekan**, Electrical & Electronic Engineering, Lagos, Nigeria.
[LinkedIn](https://www.linkedin.com/in/yusuff-abdulazeez)

## License

[MIT](LICENSE). Build it, break it, make it better.
