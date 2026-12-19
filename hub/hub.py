# hub.py : ONE program for the whole Drill Twin.
#
#   python hub.py                    real hardware (sensor box on UDP 5005, ESP32-CAM on UDP 5006)
#   python hub.py --demo             simulated board and camera, to see the screen without hardware
#   python hub.py --vision-func NAME use this function of vision_cv.py (see vision_link.py)
#
# What runs inside this one program (so nothing fights for a port):
#   drill_model.py   reads the sensor packets (vibration, current, sound, temperature) and judges the bit
#   vision_link.py   asks YOUR vision_cv.py model (or the outline check) to look at the camera picture
#   this file        joins both verdicts and serves the dashboard at http://127.0.0.1:8000 (add --share for other devices)
#
# Only simulated data has been used to test this. Never quote simulated results as real accuracy.
import argparse
import json
import math
import os
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


HERE = os.path.dirname(os.path.abspath(__file__))
NEEDED = ["hub.py", "dashboard.html", "drill_model.py", "vision_link.py", "bit_check.py"]
_missing = [f for f in NEEDED if not os.path.exists(os.path.join(HERE, f))]
if _missing:
    print("\nhub.py cannot start: these files must be in the SAME folder as hub.py:")
    for f in _missing:
        print("   missing:", f)
    print(f"\nThis folder is: {HERE}\nCopy ALL files from the 'Drill Twin hub' zip into one folder and run hub.py from there.")
    sys.exit(1)
try:
    import cv2
    import numpy as np
except ModuleNotFoundError as _e:
    print(f"\nhub.py cannot start: the Python package '{_e.name}' is not installed.")
    print("Install it once with:   pip install numpy opencv-python")
    sys.exit(1)

import drill_model as dm
import vision_link

LOCK = threading.RLock()
CAM = dict(frame=None, seen=0.0, error="")          # latest camera picture
CAM_TIMES = deque(maxlen=20)                        # arrival times of the latest pictures, to show pictures per second
HELLO_PORT = 5008                                   # the Glyph and the camera listen here to learn the laptop's address
HELLO_TARGETS = ["192.168.4.255", "192.168.4.1", "255.255.255.255"]   # DrillCAM network broadcast, the camera, any network
MESSAGES = deque(maxlen=60)                         # what the model says (same as its text screen)
EVENTS = deque(maxlen=40)                           # confirmed events and notes from the model
VISION = dict(last=None, cycle=0, checked=0.0)      # latest camera verdict
LIVE = dict(t=0.0)                                  # latest readings for the tiles, shown during learning too
PEAKS = deque(maxlen=60)                            # (time, loudest sound in a 0.1 s tick), last 3 s kept
VISION_DELAY_S = 1.0                                # look at the bit this long after a drilling cycle ends
VISION_MIN_GAP_S = 2.0
VISION_FRESH_CYCLES = 2                             # a camera verdict counts for this many cycles
ARGS = None
MODEL = None
RX = None
VIS = None


# ----------------------------------------------------------------------------- hooks into drill_model
def hub_say(text, bell=False):
    text = str(text).strip("\n")
    if text:
        MESSAGES.append(f"{time.strftime('%H:%M:%S')}  {text}")
    print(("\a" if bell else "") + str(text), flush=True)


class HubLog(dm.Log):
    def event(self, kind, detail):
        EVENTS.append(dict(t=time.strftime("%H:%M:%S"), kind=str(kind), detail=str(detail)))
        super().event(kind, detail)


dm.say = hub_say


# ----------------------------------------------------------------------------- camera
def camera_loop():
    import bit_check
    while True:
        try:
            for image in bit_check.pictures():
                if image is not None:
                    with LOCK:
                        CAM["frame"], CAM["seen"], CAM["error"] = image, time.time(), ""
                        CAM_TIMES.append(CAM["seen"])
        except OSError as e:                          # port 5006 busy: tell the screen, retry later
            CAM["error"] = f"camera port 5006 not available ({e}). Close other camera programs."
            time.sleep(3)


def demo_camera_loop():
    """A drawn picture so the camera card can be seen without hardware."""
    n = 0
    while True:
        img = np.full((240, 320, 3), 235, np.uint8)
        cv2.rectangle(img, (150, 40), (170, 240), (40, 40, 40), -1)
        cv2.putText(img, "DEMO CAMERA", (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (90, 90, 90), 1)
        cv2.putText(img, str(n % 100), (8, 230), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (160, 160, 160), 1)
        with LOCK:
            CAM["frame"], CAM["seen"] = img, time.time()
            CAM_TIMES.append(CAM["seen"])
        n += 1
        time.sleep(0.2)


class DemoVision:
    """Stand-in for the camera model in demo mode: good bit until cycle 20, then 'worn'."""
    mode, note, size = "demo", "demo camera (not a real model)", "demo"

    def refs(self):
        return []

    def check(self, frame):
        bad = len(MODEL.rows) >= 20
        return dict(result="BAD" if bad else "GOOD", at=time.strftime("%H:%M:%S"), source="demo",
                    detail="tip shape differs (demo)" if bad else "matches the good bit (demo)")

    def save_good(self, frame):
        return False, "Demo mode."


def hello_loop(targets):
    """Tell the Glyph and the camera where the laptop is. Each sends its data straight here once it hears this.
    Sending data to a broadcast address over a Wi-Fi hub is slow; sending straight to the laptop is fast."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    while True:
        for target in targets:
            try:
                sock.sendto(b"DT", (target, HELLO_PORT))
            except OSError:
                pass
        time.sleep(1.0)


def lan_addresses():
    """This laptop's addresses on the networks it is joined to (for --share)."""
    found = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.add(info[4][0])
    except OSError:
        pass
    try:
        t = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        t.connect(("192.168.4.1", 9))
        found.add(t.getsockname()[0])
        t.close()
    except OSError:
        pass
    return sorted(ip for ip in found if not ip.startswith("127."))


def run_vision(reason):
    with LOCK:
        frame = None if CAM["frame"] is None else CAM["frame"].copy()
    res = VIS.check(frame)
    with LOCK:
        VISION.update(last=res, cycle=len(MODEL.rows), checked=time.time())
    if res["result"] == "BAD":
        EVENTS.append(dict(t=res["at"], kind="CAMERA", detail=f"{res['detail']} ({reason})"))
    return res


# ----------------------------------------------------------------------------- joining the verdicts
def clean(v):
    if isinstance(v, (np.floating, float)):
        v = float(v)
        return None if math.isnan(v) or math.isinf(v) else round(v, 3)
    if isinstance(v, (np.integer,)):
        return int(v)
    return v


def learning_text(m):
    return {"zero": "Step 1 of 3: machine OFF and the room quiet (3 seconds).",
            "wait": "Step 2 of 3: switch the machine ON now. Do not drill yet (5 seconds).",
            "idle": "Step 3 of 3: machine running, not drilling (3 seconds)."}.get(m.phase, "")


def combine(m, online, v):
    """One plain verdict from the sensor model and the camera. Returns (state, sentence)."""
    if not any(online.get(k) for k in ("V", "C", "M")):
        return "NO DATA", "Waiting for the sensor box. Check its USB power and that the laptop is on the same Wi-Fi."
    if m.phase != "run":
        return "LEARNING", learning_text(m) or "Learning the machine."
    if m.state == "BROKEN":
        return "BROKEN", "STOP THE MACHINE. The bit has probably broken. Check the last holes."
    if m.state == "LEARNING":
        return "LEARNING", (f"Learning the new bit: {len(m.rows)} of {dm.BASELINE_CYCLES} cycles. "
                            "Keep drilling normal holes with a good, new bit.")
    fresh = v and v["last"] and (len(m.rows) - v["cycle"] <= VISION_FRESH_CYCLES)
    cam_bad = bool(fresh and v["last"]["result"] == "BAD")
    if cam_bad and m.state in ("WEAR", "WORN"):
        return "WORN", "The sensors and the camera both say the bit is worn. Change it now."
    if cam_bad:
        return "CHECK BIT", f"The camera sees a difference ({v['last']['detail']}). Look at the bit before the next hole."
    if m.state == "WORN":
        return "WORN", "Change the bit now."
    if m.state == "WEAR":
        est = m.life_estimate()
        extra = f" About {est} more cycles before it is worn (rough guess)." if est else ""
        return "WEAR", "The bit is starting to wear. Plan to change it soon." + extra
    return "HEALTHY", "Normal. Keep drilling."


def snapshot():
    now = time.time()
    with LOCK:
        m = MODEL
        last = RX.last
        online = {k: (now - last.get(k, 0)) < (6.0 if k == "T" else 2.0) for k in "VCMT"}
        live = LIVE

        def val(key, kind):
            return clean(live.get(key)) if (online.get(kind) and now - live.get("t", 0) < 2.0) else None

        snd_peak = None
        if online["M"]:
            recent = [p for t, p in PEAKS if now - t < 3.0]
            snd_peak = max(recent) if recent else None
        loud = bool(snd_peak is not None and m.snd_quiet and snd_peak > max(30.0, 6.0 * m.snd_quiet))
        cam_online = now - CAM["seen"] < 3.0
        fps = None
        if cam_online and len(CAM_TIMES) >= 3 and CAM_TIMES[-1] > CAM_TIMES[0]:
            fps = clean((len(CAM_TIMES) - 1) / (CAM_TIMES[-1] - CAM_TIMES[0]))
        state, sentence = combine(m, online, VISION)
        first_wear_cycle = len(m.rows) - len(m.wear_hist) + 1
        rows = []
        for i, r in enumerate(m.rows):
            rows.append(dict(n=i + 1, dur=clean(r.get("dur")), cur=clean(r.get("cur")),
                             vib=clean(r.get("vib")), snd=clean(r.get("snd"))))
        temp_rise = None
        if m.temp is not None and m.temp0 is not None:
            temp_rise = clean(m.temp - m.temp0)
        vis = VISION["last"]
        return dict(
            now=time.strftime("%H:%M:%S"), state=state, sentence=sentence, model_state=m.state, phase=m.phase,
            learn_text=learning_text(m), online=online,
            camera=dict(online=cam_online, error=CAM["error"], fps=fps, age=clean(now - CAM["seen"]) if CAM["seen"] else None),
            in_cut=bool(m.in_cut), cycles=len(m.rows), baseline_cycles=dm.BASELINE_CYCLES,
            has_base=m.base is not None, wear=[clean(w) for w in m.wear_hist[-120:]],
            wear_first=max(first_wear_cycle, 1) + max(len(m.wear_hist) - 120, 0),
            wear_at=dm.WEAR_AT, worn_at=dm.WORN_AT, life=m.life_estimate() if m.base else None,
            live=dict(amps=val("amps", "C"), vib=val("vib", "V"), snd=val("snd", "M"), snd_peak=clean(snd_peak),
                      loud=loud, temp=clean(m.temp) if online["T"] else None, temp_rise=temp_rise if online["T"] else None),
            idle=dict(amps=clean(m.idle), limit=clean(m.limit), vib=clean(m.vib_idle), snd=clean(m.snd_idle)),
            rows=rows[-10:][::-1], events=list(EVENTS)[-12:][::-1], messages=list(MESSAGES)[-14:][::-1],
            vision=dict(mode=VIS.mode, note=VIS.note, last=vis, cycle=VISION["cycle"], refs=len(VIS.refs()),
                        need=getattr(getattr(VIS, "bit_check", None), "NEED", 8)),
        )


# ----------------------------------------------------------------------------- the engine loop
def engine():
    next_tick = time.time() + dm.TICK
    seen_rows = 0
    pending = None
    silent = set()
    while True:
        time.sleep(max(0.0, next_tick - time.time()))
        now = time.time()
        next_tick += dm.TICK
        if next_tick < now:
            next_tick = now + dm.TICK
        vib_c, cur_c, snd_c, tmp_c = RX.take()
        volts = float(np.mean(cur_c)) / 1000.0 / dm.DIVIDER_RATIO if cur_c else None
        vf = dm.vib_features(vib_c)
        with LOCK:
            MODEL.step(now, volts, vf, snd_c, tmp_c[-1] if tmp_c else None)
            if volts is not None and MODEL.zero is not None:
                a = (volts - MODEL.zero) / dm.SENSITIVITY
                LIVE.update(t=now, amps=0.0 if abs(a) < dm.DEADBAND_A else a)
            if vf is not None:
                LIVE.update(t=now, vib=vf[0])
            if snd_c:
                LIVE.update(t=now, snd=float(np.mean([x[0] for x in snd_c])))
            if snd_c:
                PEAKS.append((now, max(s[1] for s in snd_c)))
            if len(MODEL.rows) < seen_rows:                      # new bit or relearn: forget the old camera verdict
                VISION.update(last=None, cycle=0)
                pending = None
            if len(MODEL.rows) > seen_rows and pending is None and now - VISION["checked"] > VISION_MIN_GAP_S:
                pending = now + VISION_DELAY_S
            seen_rows = len(MODEL.rows)
            if MODEL.phase == "run":                             # warn once when a working sensor goes silent
                for kind, name, needed in (("V", "vibration", MODEL.has_vib), ("M", "sound", MODEL.has_snd),
                                           ("C", "current", True)):
                    late = now - RX.last.get(kind, now)
                    if needed and late > 2.0 and kind not in silent:
                        hub_say(f"WARNING: no {name} data for {late:.0f} s. Check the sensor box and Wi-Fi.")
                        silent.add(kind)
                    elif late < 1.0:
                        silent.discard(kind)
        if pending and now >= pending:
            pending = None
            run_vision("after the cycle")


# ----------------------------------------------------------------------------- web page and actions
def do_action(name):
    with LOCK:
        if name == "new_bit":
            MODEL.reset_bit()
            VISION.update(last=None, cycle=0)
            hub_say("New bit: learning the baseline again. The first cycles must be a good, new bit.")
            return True, "Learning the new bit."
        if name == "relearn":
            MODEL.reset_all()
            VISION.update(last=None, cycle=0)
            hub_say("Relearning everything from step 1.")
            return True, "Starting again from step 1."
        frame = None if CAM["frame"] is None else CAM["frame"].copy()
    if name == "check_now":
        res = run_vision("manual check")
        return True, f"Camera: {res['result']}. {res['detail']}"
    if name == "save_good":
        ok, msg = VIS.save_good(frame)
        hub_say(msg)
        return ok, msg
    return False, "Unknown action."


def camera_jpeg():
    with LOCK:
        frame = None if CAM["frame"] is None else CAM["frame"].copy()
    if frame is None:
        return None
    if VIS.mode == "outline":
        import bit_check
        x0, y0, x1, y1 = bit_check.box_of(frame)
        cv2.rectangle(frame, (x0, y0), (x1, y1), (0, 200, 0), 1)
    if frame.shape[1] < 640:
        frame = cv2.resize(frame, None, fx=2, fy=2)
    return cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()


class Web(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, kind):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/":
            self.send(200, open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "dashboard.html"),
                                "rb").read(), "text/html; charset=utf-8")
        elif path == "/state":
            self.send(200, json.dumps(snapshot()).encode(), "application/json")
        elif path == "/favicon.ico":
            self.send(204, b"", "image/x-icon")
        elif path == "/cam.jpg":
            jpg = camera_jpeg()
            self.send(200, jpg, "image/jpeg") if jpg else self.send(404, b"no picture", "text/plain")
        else:
            self.send(404, b"not found", "text/plain")

    def do_POST(self):
        if self.path.startswith("/action/"):
            ok, msg = do_action(self.path[len("/action/"):])
            self.send(200, json.dumps(dict(ok=ok, msg=msg)).encode(), "application/json")
        else:
            self.send(404, b"not found", "text/plain")


def make_parser(description="Drill Twin: sensors + camera + dashboard in one program"):
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("--port", type=int, default=dm.PORT, help="UDP port of the sensor box (default 5005)")
    ap.add_argument("--http", type=int, default=8000, help="dashboard port (default 8000)")
    ap.add_argument("--size", default="1.2mm", help="bit size name for the outline-check photos")
    ap.add_argument("--vision-module", default="vision_cv")
    ap.add_argument("--vision-func", default=None)
    ap.add_argument("--share", action="store_true", help="also open the dashboard to other devices on the same Wi-Fi (phone, tablet)")
    ap.add_argument("--no-log", action="store_true")
    ap.add_argument("--no-camera", action="store_true")
    ap.add_argument("--no-browser", action="store_true")
    ap.add_argument("--demo", action="store_true", help="simulated sensor box and camera")
    ap.add_argument("--hello-to", action="append", default=[], help="extra address to announce the laptop to (for a router network: its x.x.x.255)")
    ap.add_argument("--no-hello", action="store_true", help="do not announce the laptop to the Glyph and the camera")
    return ap


def start_backend(args):
    """Everything except the screen: receivers, model, camera, engine. Used by the web page and the desktop window."""
    global ARGS, MODEL, RX, VIS
    ARGS = args

    RX = dm.Receiver(ARGS.port)
    RX.start()
    MODEL = dm.Model(HubLog(not ARGS.no_log))
    if ARGS.demo:
        VIS = DemoVision()
        threading.Thread(target=demo_camera_loop, daemon=True).start()
        here = os.path.dirname(os.path.abspath(__file__))
        subprocess.Popen([sys.executable, os.path.join(here, "fake_board.py"), "--host", "127.0.0.1",
                          "--port", str(ARGS.port), "--seconds", "900"], stdout=subprocess.DEVNULL)
    else:
        VIS = vision_link.Vision(ARGS.vision_module, ARGS.vision_func, ARGS.size)
        if not ARGS.no_camera:
            threading.Thread(target=camera_loop, daemon=True).start()
    hub_say(f"Camera check: {VIS.note}")
    if not ARGS.demo and not ARGS.no_hello:
        threading.Thread(target=hello_loop, args=(HELLO_TARGETS + ARGS.hello_to,), daemon=True).start()
        hub_say("Announcing this laptop to the Glyph and the camera every second, so they send straight to it.")
    threading.Thread(target=engine, daemon=True).start()



def main():
    start_backend(make_parser().parse_args())
    server = ThreadingHTTPServer(("0.0.0.0" if ARGS.share else "127.0.0.1", ARGS.http), Web)
    url = f"http://127.0.0.1:{ARGS.http}"
    if ARGS.share:
        for ip in lan_addresses():
            hub_say(f"Other devices on this Wi-Fi can open: http://{ip}:{ARGS.http}   (anyone on it can press the buttons)")
    hub_say(f"Dashboard: {url}   (sensor box -> UDP {ARGS.port}, camera -> UDP 5006). Ctrl+C to stop.")
    if not ARGS.no_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
