"""
ARGUS - Autonomous face tracking  (laptop side)
ESP32-CAM video  ->  OpenCV + YuNet face detection  ->  HUD  ->  UDP  ->  ESP32 pan/tilt servos

Needs only:  pip install opencv-python numpy

KEYS
  q  quit              t  tracking on/off      h  help on/off
  [ / ]  resolution    - / =  JPEG quality     b / B  brightness -/+
  c / C  contrast -/+  f  vertical flip        m  mirror
  r  rotate 180 (local) l  flash LED on/off    s  save screenshot
  v  servo output on/off
"""
import math
import os

# Low-latency FFmpeg flags for the MJPEG stream. Must be set BEFORE importing cv2.
# If the stream ever fails to open, set this to False.
LOW_LATENCY = True
if LOW_LATENCY:
    os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS",
                          "fflags;nobuffer|flags;low_delay|probesize;32|analyzeduration;0")

import socket
import threading
import time
import urllib.request

import cv2
import numpy as np

# ================== SETTINGS ==================
CAM_IP = "192.168.x.x"          # <-- ESP32-CAM IP (video stream), numbers only, no http://
ESP32_IP = "192.168.x.x"        # <-- ESP32 pan/tilt board IP (servo commands)
STREAM_PORT = 81                # CameraWebServer stream port
DISPLAY_SCALE = 2               # window size multiplier (HUD is drawn crisp at this size)
DETECT_SCORE = 0.6              # face confidence threshold (0-1)
HOLD_FRAMES = 8                 # keep the lock this many frames after losing the face
DEADZONE = 0.08                 # "on target" radius, fraction of half-width
ROTATE_180 = False              # start with the image rotated?
SERVO_LINK = True               # send tracking error to the ESP32 pan/tilt board
ESP32_UDP_PORT = 4210           # must match the pan/tilt sketch

# Camera settings pushed to the ESP32 on start (None = leave as is)
START_SETTINGS = {"framesize": 5, "quality": 12}   # 5 = QVGA 320x240

MODEL_URL = ("https://github.com/opencv/opencv_zoo/raw/main/models/"
             "face_detection_yunet/face_detection_yunet_2023mar.onnx")
MODEL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "face_detection_yunet_2023mar.onnx")

# ESP32 framesize ids -> (name, id)
RESOLUTIONS = [("160x120", 0), ("320x240", 5), ("352x288", 6), ("640x480", 8), ("800x600", 9)]

# HUD colours (BGR)
CYAN = (255, 230, 0)
AMBER = (0, 190, 255)
RED = (60, 60, 255)
WHITE = (235, 235, 235)
GREEN = (120, 255, 120)


# ================== STREAM READER (kills the lag) ==================
class StreamReader(threading.Thread):
    """Reads the MJPEG stream in the background and only keeps the NEWEST frame."""

    def __init__(self, url):
        super().__init__(daemon=True)
        self.url = url
        self.frame = None
        self.frame_id = 0
        self.lock = threading.Lock()
        self.running = True
        self.connected = False

    def run(self):
        cap = None
        while self.running:
            if cap is None or not cap.isOpened():
                self.connected = False
                cap = cv2.VideoCapture(self.url)
                if not cap.isOpened():
                    time.sleep(1.0)
                    continue
            ok, frame = cap.read()
            if not ok:
                self.connected = False
                cap.release()
                cap = None
                time.sleep(0.5)
                continue
            self.connected = True
            with self.lock:
                self.frame = frame
                self.frame_id += 1
        if cap is not None:
            cap.release()

    def latest(self):
        with self.lock:
            return self.frame, self.frame_id

    def stop(self):
        self.running = False


# ================== CAMERA CONTROL (ESP32 /control endpoint) ==================
class CameraControl:
    def __init__(self, ip):
        self.base = f"http://{ip}"
        self.state = {"framesize": 5, "quality": 12, "brightness": 0, "contrast": 0,
                      "vflip": 0, "hmirror": 0, "led": 0}
        self.status = "ready"

    def _send(self, var, val):
        try:
            urllib.request.urlopen(f"{self.base}/control?var={var}&val={val}", timeout=3).read()
            self.status = f"{var}={val} OK"
        except Exception:
            self.status = f"{var}={val} FAILED"

    def set(self, var, val):
        key = "led" if var == "led_intensity" else var
        self.state[key] = val
        threading.Thread(target=self._send, args=(var, val), daemon=True).start()

    def step(self, var, delta, lo, hi):
        self.set(var, int(max(lo, min(hi, self.state[var] + delta))))

    def toggle(self, var):
        self.set(var, 0 if self.state[var] else 1)

    def led(self):
        self.set("led_intensity", 0 if self.state["led"] else 255)


# ================== DETECTION ==================
class FaceDetector:
    """YuNet (accurate, fast). Falls back to Haar if the model can't be downloaded."""

    def __init__(self):
        self.yunet = None
        self.haar = None
        self.name = "HAAR"
        try:
            if not os.path.exists(MODEL_PATH) or os.path.getsize(MODEL_PATH) < 100000:
                print("Downloading YuNet face model (one time, ~230 KB)...")
                urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)
            self.yunet = cv2.FaceDetectorYN.create(MODEL_PATH, "", (320, 240), DETECT_SCORE, 0.3, 5000)
            self.name = "YUNET"
        except Exception as e:
            print(f"[!] YuNet unavailable ({e}). Using Haar fallback.")
            print(f"    Download the model manually from:\n    {MODEL_URL}\n"
                  f"    and save it next to face_tracker.py")
            self.haar = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")

    def detect(self, frame):
        """Returns list of dicts: box (x,y,w,h), score, landmarks (5x2 or None)."""
        h, w = frame.shape[:2]
        out = []
        if self.yunet is not None:
            self.yunet.setInputSize((w, h))
            _, faces = self.yunet.detect(frame)
            if faces is not None:
                for f in faces:
                    out.append({"box": f[:4].astype(float), "score": float(f[14]),
                                "lm": f[4:14].reshape(5, 2)})
        else:
            gray = cv2.equalizeHist(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY))
            for (x, y, bw, bh) in self.haar.detectMultiScale(gray, 1.1, 5, minSize=(30, 30)):
                out.append({"box": np.array([x, y, bw, bh], float), "score": 0.0, "lm": None})
        return out


# ================== TRACKER STATE ==================
class Target:
    """Adaptive smoothing: calm when still, fast when the face moves quickly."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.x = self.y = self.w = self.h = None
        self.lost = 0

    @property
    def active(self):
        return self.x is not None

    def update(self, box):
        bx, by, bw, bh = box
        cx, cy = bx + bw / 2, by + bh / 2
        if not self.active:
            self.x, self.y, self.w, self.h = cx, cy, bw, bh
        else:
            dist = math.hypot(cx - self.x, cy - self.y)
            a = min(0.85, 0.25 + dist / 60.0)          # fast move -> higher alpha
            self.x += a * (cx - self.x)
            self.y += a * (cy - self.y)
            self.w += 0.3 * (bw - self.w)
            self.h += 0.3 * (bh - self.h)
        self.lost = 0


# ================== HUD DRAWING ==================
def _line(img, p1, p2, color, t=1):
    cv2.line(img, (int(p1[0]), int(p1[1])), (int(p2[0]), int(p2[1])), color, t, cv2.LINE_AA)


def corner_box(img, x1, y1, x2, y2, color, t=2):
    L = int(min(x2 - x1, y2 - y1) * 0.28) + 6
    for (px, py, dx, dy) in [(x1, y1, 1, 1), (x2, y1, -1, 1), (x1, y2, 1, -1), (x2, y2, -1, -1)]:
        _line(img, (px, py), (px + dx * L, py), color, t)
        _line(img, (px, py), (px, py + dy * L), color, t)


def reticle(img, c, r, angle, color):
    for k in range(4):
        cv2.ellipse(img, (int(c[0]), int(c[1])), (int(r), int(r)), 0,
                    angle + k * 90, angle + k * 90 + 55, color, 2, cv2.LINE_AA)
    cv2.circle(img, (int(c[0]), int(c[1])), int(r * 0.55), color, 1, cv2.LINE_AA)


def panel(img, x, y, w, h, alpha=0.55):
    roi = img[y:y + h, x:x + w]
    dark = np.zeros_like(roi)
    cv2.addWeighted(dark, alpha, roi, 1 - alpha, 0, roi)
    cv2.rectangle(img, (x, y), (x + w, y + h), (90, 90, 90), 1, cv2.LINE_AA)


def text(img, s, pos, color=WHITE, scale=0.5, t=1):
    cv2.putText(img, s, (int(pos[0]), int(pos[1])), cv2.FONT_HERSHEY_DUPLEX, scale, color, t, cv2.LINE_AA)


def draw_hud(img, target, face, status, ex, ey, fps, res, det_name, cam_status,
             tracking_on, show_help, cam_state, t_now, servo_on=False):
    H, W = img.shape[:2]
    cx, cy = W // 2, H // 2
    col = {"LOCKED": CYAN, "ON TARGET": GREEN, "HOLD": AMBER, "SEARCHING": RED, "OFF": WHITE}[status]

    # frame brackets + centre crosshair + deadzone
    corner_box(img, 8, 8, W - 8, H - 8, (140, 140, 140), 1)
    dz = int(DEADZONE * (W / 2))
    cv2.circle(img, (cx, cy), dz, (150, 150, 150), 1, cv2.LINE_AA)
    for d in (-1, 1):
        _line(img, (cx + d * (dz + 4), cy), (cx + d * (dz + 14), cy), WHITE, 1)
        _line(img, (cx, cy + d * (dz + 4)), (cx, cy + d * (dz + 14)), WHITE, 1)

    if tracking_on and target.active:
        tx, ty = target.x, target.y
        bw, bh = target.w, target.h
        x1, y1, x2, y2 = tx - bw / 2, ty - bh / 2, tx + bw / 2, ty + bh / 2

        # line from centre to target
        _line(img, (cx, cy), (tx, ty), col, 1)
        corner_box(img, x1, y1, x2, y2, col, 2)
        reticle(img, (tx, ty), max(bw, bh) * 0.28 + 6, (t_now * 120) % 360, col)
        cv2.circle(img, (int(tx), int(ty)), 3, col, -1, cv2.LINE_AA)

        # facial landmarks
        if face is not None and face["lm"] is not None:
            for (lx, ly) in face["lm"]:
                cv2.circle(img, (int(lx), int(ly)), 2, WHITE, -1, cv2.LINE_AA)

        # tag above the box
        tag = f"TGT-01  {face['score'] * 100:.0f}%" if face and face["score"] else "TGT-01"
        text(img, tag, (x1, y1 - 8), col, 0.45)
        text(img, f"{int(bw)}x{int(bh)}px", (x1, y2 + 18), col, 0.4)
    elif tracking_on:
        # idle scanner sweep
        sx = int(8 + (W - 16) * (0.5 + 0.5 * math.sin(t_now * 2.0)))
        _line(img, (sx, 14), (sx, H - 14), (0, 120, 160), 1)
        text(img, "SCANNING...", (cx - 55, H - 24), AMBER, 0.55)

    # telemetry panel
    px, py, pw, ph = 14, 14, 215, 118
    panel(img, px, py, pw, ph)
    text(img, "FACE TRACK // ESP32-CAM", (px + 8, py + 18), WHITE, 0.45)
    cv2.circle(img, (px + pw - 14, py + 13), 5, col, -1, cv2.LINE_AA)
    text(img, f"STATUS  {status}", (px + 8, py + 40), col, 0.5)
    if ex is not None:
        text(img, f"ERR X {ex:+.3f}", (px + 8, py + 62), WHITE, 0.5)
        text(img, f"ERR Y {ey:+.3f}", (px + 8, py + 82), WHITE, 0.5)
    else:
        text(img, "ERR X  ---", (px + 8, py + 62), (140, 140, 140), 0.5)
        text(img, "ERR Y  ---", (px + 8, py + 82), (140, 140, 140), 0.5)
    text(img, f"{fps:4.1f} FPS  {res}  {det_name}", (px + 8, py + 104), (170, 170, 170), 0.42)

    # error bars along the bottom/right edges
    if ex is not None:
        bx = int(cx + max(-1, min(1, ex)) * (W / 2 - 20))
        cv2.rectangle(img, (cx, H - 14), (bx, H - 10), col, -1)
        by = int(cy + max(-1, min(1, ey)) * (H / 2 - 20))
        cv2.rectangle(img, (W - 14, cy), (W - 10, by), col, -1)

    # direction hint (what a servo would do)
    if ex is not None and status != "ON TARGET":
        hx = "RIGHT" if ex > 0 else "LEFT"
        hy = "DOWN" if ey > 0 else "UP"
        text(img, f"{hx} / {hy}", (W - 140, 30), col, 0.5)

    # bottom-right camera status
    text(img, f"CAM: {cam_status}", (W - 230, H - 26), (170, 170, 170), 0.4)
    sv_col = GREEN if (servo_on and status in ("LOCKED", "ON TARGET")) else (170, 170, 170)
    text(img, f"SERVO LINK: {'TX' if servo_on else 'OFF'}", (W - 230, H - 44), sv_col, 0.4)

    if show_help:
        lines = ["[ ] res   - = quality", "b/B bright  c/C contrast", "f flip  m mirror  r rot180",
                 "l LED  t track  s shot  q quit", "v servo link on/off"]
        panel(img, 14, H - 118, 250, 98)
        for i, s in enumerate(lines):
            text(img, s, (22, H - 98 + i * 18), (200, 200, 200), 0.42)
        text(img, f"res={cam_state['framesize']} q={cam_state['quality']} "
                  f"br={cam_state['brightness']} ct={cam_state['contrast']}",
             (22, H - 6), (120, 120, 120), 0.38)


# ================== MAIN ==================
def main():
    if "x" in CAM_IP.lower() or "x" in ESP32_IP.lower():
        print("Set CAM_IP and ESP32_IP at the top of the file (numbers only, e.g. 192.168.43.57)")
        return

    stream = StreamReader(f"http://{CAM_IP}:{STREAM_PORT}/stream")
    stream.start()
    cam = CameraControl(CAM_IP)
    detector = FaceDetector()
    target = Target()

    for k, v in (START_SETTINGS or {}).items():
        cam.set(k, v)

    rotate = ROTATE_180
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    servo_on = SERVO_LINK
    tracking_on = True
    show_help = True
    last_id = -1
    face = None
    status = "SEARCHING"
    ex = ey = None
    fps, fps_t, fps_n = 0.0, time.time(), 0
    res_idx = 1
    disp = None

    cv2.namedWindow("ESP32-CAM Face Tracking", cv2.WINDOW_NORMAL)   # drag corners / maximize to resize
    print(f"Detector     : {detector.name}")
    print(f"Video stream : {CAM_IP}:{STREAM_PORT}")
    print(f"Servo target : {ESP32_IP}:{ESP32_UDP_PORT}")
    print("Press h in the window for keyboard shortcuts")

    while True:
        frame, fid = stream.latest()
        if frame is None:
            wait = np.zeros((240, 320, 3), np.uint8)
            text(wait, "CONNECTING TO ESP32-CAM...", (20, 125), AMBER, 0.6)
            cv2.imshow("ESP32-CAM Face Tracking", wait)
            if cv2.waitKey(100) & 0xFF == ord("q"):
                break
            continue

        if fid != last_id:
            last_id = fid
            fps_n += 1
            if time.time() - fps_t >= 1.0:
                fps = fps_n / (time.time() - fps_t)
                fps_n, fps_t = 0, time.time()

            if rotate:
                frame = cv2.rotate(frame, cv2.ROTATE_180)
            h, w = frame.shape[:2]

            face = None
            if tracking_on:
                faces = detector.detect(frame)
                if faces:
                    face = max(faces, key=lambda f: f["box"][2] * f["box"][3])
                    target.update(face["box"])
                else:
                    target.lost += 1
                    if target.lost > HOLD_FRAMES:
                        target.reset()

            if tracking_on and target.active:
                ex = (target.x - w / 2) / (w / 2)      # -1 (left) .. +1 (right)
                ey = (target.y - h / 2) / (h / 2)      # -1 (top)  .. +1 (bottom)
                if target.lost > 0:
                    status = "HOLD"
                elif math.hypot(ex, ey) < DEADZONE:
                    status = "ON TARGET"
                else:
                    status = "LOCKED"
            else:
                ex = ey = None
                status = "SEARCHING" if tracking_on else "OFF"

            # build display frame at higher res so the HUD is crisp
            disp = cv2.resize(frame, None, fx=DISPLAY_SCALE, fy=DISPLAY_SCALE,
                              interpolation=cv2.INTER_CUBIC)
            S = DISPLAY_SCALE
            scaled_target = Target()
            if target.active:
                scaled_target.x, scaled_target.y = target.x * S, target.y * S
                scaled_target.w, scaled_target.h = target.w * S, target.h * S
            scaled_face = None
            if face is not None:
                scaled_face = {"score": face["score"],
                               "lm": None if face["lm"] is None else face["lm"] * S}
            draw_hud(disp, scaled_target, scaled_face, status, ex, ey, fps,
                     f"{w}x{h}", detector.name, cam.status, tracking_on, show_help,
                     cam.state, time.time(), servo_on)

            # send the tracking error straight to the ESP32 pan/tilt board
            if servo_on and status in ("LOCKED", "ON TARGET"):
                try:
                    sock.sendto(f"{ex:.3f},{ey:.3f}\n".encode(), (ESP32_IP, ESP32_UDP_PORT))
                except OSError:
                    pass

            cv2.imshow("ESP32-CAM Face Tracking", disp)

        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        elif key == ord("t"):
            tracking_on = not tracking_on
            target.reset()
        elif key == ord("h"):
            show_help = not show_help
        elif key == ord("v"):
            servo_on = not servo_on
        elif key == ord("r"):
            rotate = not rotate
        elif key == ord("f"):
            cam.toggle("vflip")
        elif key == ord("m"):
            cam.toggle("hmirror")
        elif key == ord("l"):
            cam.led()
        elif key == ord("b"):
            cam.step("brightness", -1, -2, 2)
        elif key == ord("B"):
            cam.step("brightness", +1, -2, 2)
        elif key == ord("c"):
            cam.step("contrast", -1, -2, 2)
        elif key == ord("C"):
            cam.step("contrast", +1, -2, 2)
        elif key == ord("-"):
            cam.step("quality", +2, 4, 63)           # higher number = lower quality
        elif key == ord("="):
            cam.step("quality", -2, 4, 63)
        elif key in (ord("["), ord("]")):
            res_idx = max(0, min(len(RESOLUTIONS) - 1, res_idx + (1 if key == ord("]") else -1)))
            cam.set("framesize", RESOLUTIONS[res_idx][1])
            target.reset()
        elif key == ord("s") and disp is not None:
            name = time.strftime("shot_%Y%m%d_%H%M%S.png")
            cv2.imwrite(name, disp)
            cam.status = f"saved {name}"

    stream.stop()
    cv2.destroyAllWindows()


if __name__ == "__main__":
    main()
