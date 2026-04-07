"""
RemoteDesk – Native-feel remote desktop via WebSocket binary streaming
Install: pip install flask flask-sock pyautogui mss numpy pillow
Optional: pip install PyTurboJPEG
Run: python app.py
"""

import asyncio, base64, functools, io, json, struct, threading, time
import mss, numpy as np, pyautogui
from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from flask_sock import Sock

# ── TurboJPEG (optional fast path) ───────────────────────────────────────────
try:
    from turbojpeg import TurboJPEG, TJPF_BGR, TJSAMP_420
    import os
    candidates = [
        r"C:\libjpeg-turbo64\bin\turbojpeg.dll",
        r"C:\libjpeg-turbo\bin\turbojpeg.dll",
        r"C:\Program Files\libjpeg-turbo64\bin\turbojpeg.dll",
    ]
    lib = next((p for p in candidates if os.path.exists(p)), None)
    tj = TurboJPEG(lib)
    USE_TURBO = True
    print("✓ TurboJPEG active")
except Exception:
    USE_TURBO = False
    print("⚠  Using Pillow (pip install PyTurboJPEG for speed)")


# ── Flask ─────────────────────────────────────────────────────────────────────
app  = Flask(__name__)
sock = Sock(app)
app.secret_key = "change-this-in-production"

USERS = {"admin": "password123"}

pyautogui.FAILSAFE = False
pyautogui.PAUSE    = 0

stream_quality = 50   # JPEG quality 1-95
stream_fps     = 75   # target FPS

# ── Auth decorators ───────────────────────────────────────────────────────────
def login_required(f):
    @functools.wraps(f)
    def d(*a, **kw):
        if not session.get("logged_in"):
            return redirect(url_for("login"))
        return f(*a, **kw)
    return d

def api_auth(f):
    @functools.wraps(f)
    def d(*a, **kw):
        if not session.get("logged_in"):
            return jsonify({"error": "Unauthorized"}), 401
        return f(*a, **kw)
    return d

# ── JPEG encode ───────────────────────────────────────────────────────────────
def encode_jpeg(raw) -> bytes:
    if USE_TURBO:
        arr = np.frombuffer(raw.bgra, dtype=np.uint8).reshape(raw.height, raw.width, 4)
        bgr = np.ascontiguousarray(arr[:, :, :3])
        return tj.encode(bgr, quality=stream_quality,
                         pixel_format=TJPF_BGR, jpeg_subsample=TJSAMP_420)
    from PIL import Image as PILImage
    img = PILImage.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=stream_quality, optimize=False, subsampling=2)
    return buf.getvalue()

# ── WebSocket stream (binary frames, no HTTP overhead) ───────────────────────
@sock.route("/ws/stream")
def ws_stream(ws):
    if not session.get("logged_in"):
        ws.close()
        return
    interval = 1.0 / stream_fps
    with mss.mss() as sct:
        mon = sct.monitors[1]
        while True:
            t0 = time.perf_counter()
            try:
                raw = sct.grab(mon)
                jpg = encode_jpeg(raw)
                # Prepend 4-byte little-endian width + 4-byte height for client
                header = struct.pack("<II", raw.width, raw.height)
                ws.send(header + jpg)
            except Exception as e:
                print(f"stream err: {e}")
                break
            elapsed = time.perf_counter() - t0
            wait = interval - elapsed
            if wait > 0:
                time.sleep(wait)

# ── WebSocket input (low-latency mouse/keyboard over WS) ─────────────────────
@sock.route("/ws/input")
def ws_input(ws):
    if not session.get("logged_in"):
        ws.close()
        return
    sw, sh = pyautogui.size()
    while True:
        try:
            msg = ws.receive(timeout=30)
            if msg is None:
                break
            d = json.loads(msg)
            t = d.get("t")
            if t == "mm":   # mouse move
                pyautogui.moveTo(int(d["x"] * sw), int(d["y"] * sh), duration=0)
            elif t == "mc": # mouse click
                pyautogui.click(int(d["x"] * sw), int(d["y"] * sh),
                                button=d.get("b", "left"))
            elif t == "rel":
                dx = d.get("dx", 0)
                dy = d.get("dy", 0)

                x, y = pyautogui.position()
                pyautogui.moveRel(dx, dy, duration=0)
            elif t == "md": # double click
                pyautogui.doubleClick(int(d["x"] * sw), int(d["y"] * sh))
            elif t == "ms": # scroll
                pyautogui.scroll(int(d.get("a", 3)))
            elif t == "mr": # drag
                pyautogui.moveTo(int(d["x1"] * sw), int(d["y1"] * sh))
                pyautogui.dragTo(int(d["x2"] * sw), int(d["y2"] * sh), duration=0.15, button="left")
            elif t == "kp": # key press
                key = d.get("k", "")
                if key: pyautogui.press(key)
            elif t == "kt": # type text
                pyautogui.typewrite(d.get("v", ""), interval=0.01)
            elif t == "kh": # hotkey
                keys = d.get("keys", [])
                if keys: pyautogui.hotkey(*keys)
            elif t == "cfg":
                global stream_quality, stream_fps
                if "q" in d: stream_quality = max(10, min(95, int(d["q"])))
                if "fps" in d: stream_fps   = max(1, min(120, int(d["fps"])))
        except Exception as e:
            print(f"input err: {e}")
            break

# ── REST routes ───────────────────────────────────────────────────────────────
@app.route("/")
@login_required
def index():
    return render_template("index.html")

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        data = request.get_json() or request.form
        if USERS.get(data.get("username", "")) == data.get("password", ""):
            session["logged_in"] = True
            return jsonify({"success": True})
        return jsonify({"error": "Invalid credentials"}), 401
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/screenshot")
@api_auth
def screenshot():
    with mss.mss() as sct:
        raw = sct.grab(sct.monitors[1])
    jpg = encode_jpeg(raw)
    return jsonify({"image": base64.b64encode(jpg).decode(),
                    "w": raw.width, "h": raw.height})


# ── HTML ──────────────────────────────────────────────────────────────────────



if __name__ == "__main__":
    print("RemoteDesk — WebSocket native-feel mode")
    print(f"TurboJPEG: {'✓ active' if USE_TURBO else '✗ using Pillow'}")

    app.run(host="0.0.0.0", port=5000, debug=False, threaded=True)