# DRILL TWIN: one live dashboard for the whole project.
# Needs drill.py, detect.py and bit_check.py in the same folder.
#   python twin.py         real data (vibration ESP32 on port 5005, camera on port 5006)
#   python twin.py demo    made-up data, to see the screen without hardware
import glob, json, os, sys, threading, time, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import cv2
import numpy as np
import bit_check, detect
from drill import parse, wifi_bytes

DEMO = "demo" in sys.argv[1:]
if DEMO:                                   # never touch the real baseline or log
    detect.BASELINE, detect.LOG = "demo_baseline.npz", "demo_log.csv"
    for f in (detect.BASELINE, detect.LOG):
        if os.path.exists(f):
            os.remove(f)

lock = threading.RLock()
S = dict(monitor=None, gravity=None, early=[], start=None, rate=0.0, got=0, tick=time.time(),
         seen=0.0, cam_seen=0.0, wave=np.zeros(0), holes=[], alarm=None, temp=None, mv=None,
         image=None, size="1.2mm", bit=None, messages=[], fresh=False, note="Waiting for the sensor board",
         since=0, tlog=[], tbase=[], base_temp=None, dose=0.0, dose_t=None, hist=[], hist_t=0.0, view="bit", hole_result=None, total=0,
         snd=[], hole_snd=[], snd_ref=[], snd_idle=[])

HOLES_RATED = 300        # ASSUMED holes a bit lasts: calibrate on real bits
HEAT_FULL = 10.0         # ASSUMED air warming (C) that counts as full heat stress
HOLE_TOL = 0.08          # mm: how far a hole's diameter may be from the drill size
SCALE_FILE = "demo_scale.txt" if DEMO else "hole_scale.txt"
MEANING = {"RMS": "the overall vibration strength", "crest factor": "sharp spikes",
           "kurtosis": "sudden bursts", "energy d1": "the 250-500 Hz vibration",
           "energy d2": "the 125-250 Hz vibration", "energy d3": "the 62-125 Hz vibration",
           "energy a3": "the slow vibration (below 62 Hz)", "detail kurtosis": "short clicks",
           "spectral centroid": "the average frequency", "rotation tone": "the spindle-speed vibration"}


def say(text):
    S["messages"] = S["messages"][-39:] + [time.strftime("%H:%M:%S  ") + str(text)]


class Twin(detect.Detector):
    """The same detector as detect.py, but it also hands each result to the screen."""
    def log(self, row):
        super().log(row)
        keys = "time n strength ratio d limit state feature current temp check".split()
        hole = dict(zip(keys, row))
        inside = [v for c, v in S["hole_snd"] if self.starts and c > self.starts[-1]]
        hole["sound"] = None
        if inside:
            loud = float(np.mean(inside))
            if len(S["snd_ref"]) < 10 and hole["state"] == "ok":
                S["snd_ref"].append(loud)
            elif len(S["snd_ref"]) >= 10:
                hole["sound"] = round(loud / float(np.median(S["snd_ref"])), 2)
        S["hole_snd"] = []
        S["holes"] = S["holes"] + [hole]
        level = 3 if hole["state"].startswith("POSSIBLE") else 2 if hole["state"].startswith("DAMAGE") else 0
        if level and (not S["alarm"] or level >= S["alarm"]["level"]):   # stays until acknowledged
            S["alarm"] = dict(level=level, text=hole["state"], hole=hole["n"], time=hole["time"],
                              check=hole["check"])


def track_temperature(now, temp):
    """Keep the temperature history, the starting temperature and the thermal dose (C x minutes)."""
    if S["base_temp"] is None:
        S["tbase"].append(temp)
        if len(S["tbase"]) >= 5:
            S["base_temp"] = float(np.median(S["tbase"]))
        return
    if S["dose_t"] is not None:
        S["dose"] += max(0.0, temp - S["base_temp"]) * min(now - S["dose_t"], 5) / 60
    S["dose_t"] = now
    if not S["tlog"] or now - S["tlog"][-1][0] >= 1:
        S["tlog"] = S["tlog"][-599:] + [(now, temp)]


def temperature_facts():
    """(rise above the start in C, rate in C per minute over the last 2 minutes), or None."""
    if S["base_temp"] is None or S["temp"] is None:
        return None
    recent = [(t, v) for t, v in S["tlog"] if t > time.time() - 120]
    rate = None
    if len(recent) >= 10 and recent[-1][0] - recent[0][0] >= 20:
        rate = float(np.polyfit([t for t, _ in recent], [v for _, v in recent], 1)[0] * 60)
    return S["temp"] - S["base_temp"], rate


def stress_of(recent):
    """Stress built up since the bit was fitted, 0-100 %, and its four parts (each 0-1)."""
    ratios = [h["d"] / h["limit"] for h in recent[-5:]] if recent else []
    loads = [h["current"] for h in recent[-5:] if h["current"] not in ("", None)]
    facts = temperature_facts()
    parts = dict(
        cycles=min(1.0, len(recent) / HOLES_RATED),
        vibration=min(1.0, max(0.0, (float(np.median(ratios)) - 0.3) / 0.7)) if ratios else 0.0,
        load=min(1.0, max(0.0, (float(np.mean(loads)) - 1) / 0.5)) if loads else 0.0,
        heat=min(1.0, max(0.0, facts[0] / HEAT_FULL)) if facts else 0.0)
    total = 0.35 * parts["cycles"] + 0.35 * parts["vibration"] + 0.15 * parts["load"] + 0.15 * parts["heat"]
    return int(round(100 * total)), {k: int(round(100 * v)) for k, v in parts.items()}


def feed(samples, side):
    """One block of readings in g, plus (mV, temperature) pairs."""
    with lock:
        now = time.time()
        S["seen"] = now
        S["got"] += len(samples)
        if now - S["tick"] >= 1:
            S["rate"], S["got"], S["tick"] = S["got"] / (now - S["tick"]), 0, now
        for mv, temp in side:
            S["mv"] = mv * detect.DIVIDER
            S["temp"] = temp if temp is not None else S["temp"]
            if temp is not None:
                track_temperature(now, temp)
            if S["monitor"]:
                S["monitor"].side(mv, temp)
        m = S["monitor"]
        if side and now - S["hist_t"] > 0.2:
            idle = float(np.median(m.idle_amps)) if m and m.idle_amps else None
            amps = m.amps[-1][1] - idle if m and m.amps and idle is not None else 0.0
            S["hist"], S["hist_t"] = S["hist"][-149:] + [(round(amps * 1000, 1), S["temp"])], now
        if not len(samples):
            return
        moving = np.linalg.norm(samples - samples.mean(0), axis=1)
        S["wave"] = np.append(S["wave"], moving)[-3000:]
        if S["monitor"]:
            S["monitor"].add(samples)
            return
        S["start"] = S["start"] or now                     # first 3 s: check the sensor
        S["early"].append(samples)
        S["note"] = "Checking the sensor: keep still"
        if now - S["start"] < (0.5 if DEMO else 3):
            return
        data = np.vstack(S["early"])
        rate = len(data) / max(now - S["start"], 1e-6)
        gravity = data.mean(0)
        S["early"], S["start"] = [], None
        if not DEMO and not (850 < rate < 1150 and 0.8 < np.linalg.norm(gravity) < 1.2):
            S["note"] = (f"Bad sensor data: {rate:.0f} samples/s, gravity {np.linalg.norm(gravity):.2f} g "
                         "(need about 1000 and 1)")
            return
        S["gravity"] = gravity
        S["monitor"] = Twin(gravity, say=say, fresh=S["fresh"])
        S["monitor"].add(data)
        S["note"] = ""


def feed_audio(samples):
    """One block of microphone samples (16-bit)."""
    with lock:
        now, m = time.time(), S["monitor"]
        x = samples / 32768.0
        S["snd"] = [c for c in S["snd"] if now - c[0] < 2] + [(now, x)]
        loud = float((x - x.mean()).std())
        if m and m.hole:
            S["hole_snd"] = S["hole_snd"][-200:] + [(m.count + len(m.pending), loud)]
        else:
            S["snd_idle"] = S["snd_idle"][-100:] + [loud]


def sound_view():
    """The last 2 seconds as 300 points (the biggest swing in each slice), in % of full scale."""
    now = time.time()
    chunks = [x for t, x in S["snd"] if now - t < 2]
    if not chunks:
        return [], None
    x = np.concatenate(chunks)
    x = x - x.mean()
    if len(x) < 300:
        return [], None
    wave = [round(float(c[np.abs(c).argmax()]) * 100, 2) for c in np.array_split(x, 300)]
    return wave, round(float(np.concatenate(chunks[-5:]).std()) * 100, 2)


def read_sensors():
    buf = bytearray()
    for chunk in wifi_bytes():
        buf += chunk
        frames = parse(buf)
        sound = b"".join(p for t, _, p in frames if t == "A")
        if sound:
            feed_audio(np.frombuffer(sound, "<i2"))
        if any(t != "A" for t, _, _ in frames):
            raw = b"".join(p for t, _, p in frames if t == "V")
            feed(np.frombuffer(raw, ">i2").reshape(-1, 3) / 4096, list(detect.side_values(frames)))


def read_camera():
    for image in bit_check.pictures():
        if image is not None:
            S["image"], S["cam_seen"] = image, time.time()


def references():
    folder = os.path.join("demo_refs" if DEMO else "bit_refs", S["size"])
    os.makedirs(folder, exist_ok=True)
    return folder, sorted(glob.glob(folder + "/*.png"))


def action(name, value):
    with lock:
        folder, files = references()
        if name == "ack":
            S["alarm"], S["since"], S["dose"] = None, len(S["holes"]), 0.0
            if S["monitor"]:
                S["monitor"].flags, S["monitor"].weak, S["monitor"].missing_told = [], 0, False
                S["monitor"].starts = []
            say("Operator: bit checked or replaced, health tracking restarted")
        elif name == "relearn":
            S.update(monitor=None, fresh=True, holes=[], since=0, alarm=None, early=[], start=None,
                     snd_ref=[], hole_snd=[])
            say("Learning again: keep still for 3 seconds, then drill 30 good holes")
        elif name == "size" and value in ("1.2mm", "1.4mm", "1.6mm", "1.8mm"):
            S["size"], S["bit"], S["hole_result"] = value, None, None
        elif name == "forget":
            for f in files:
                os.remove(f)
            S["bit"] = None
            say("Good photos forgotten for " + S["size"])
        elif name == "view" and value in ("bit", "hole"):
            S["view"] = value
        elif name in ("scale", "hole"):
            check_hole(name)
        elif name in ("good", "check"):
            S["view"] = "bit"
            if S["image"] is None:
                S["bit"] = dict(result="NO CAMERA", detail="No picture yet")
                return
            found, problem = bit_check.measure(S["image"])
            goods = [m for m, _ in (bit_check.measure(cv2.imread(f)) for f in files) if m]
            if found is None:
                S["bit"] = dict(result="NOT USED", detail=problem)
            elif name == "good":
                cv2.imwrite(f"{folder}/{time.time_ns()}.png", S["image"])
                S["bit"] = dict(result="SAVED", detail=f"good photo {len(goods) + 1} of {bit_check.NEED}")
            elif len(goods) < bit_check.NEED:
                S["bit"] = dict(result="NOT READY",
                                detail=f"save {bit_check.NEED} good photos first (have {len(goods)})")
            else:
                faults, detail = bit_check.judge(found, goods)
                S["bit"] = dict(result="BAD" if faults else "GOOD",
                                detail=", ".join(faults or ["matches the good bit"]) + " | " + detail)
                say(f"Camera check {S['size']}: {S['bit']['result']}  {S['bit']['detail']}")


def find_hole(image):
    """The roundest dark spot inside the box: (contour, diameter in pixels, roundness 0-1)."""
    x0, y0, x1, y1 = bit_check.box_of(image)
    grey = cv2.GaussianBlur(cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY), (5, 5), 0)
    _, mask = cv2.threshold(grey, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    best = None
    for c in cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)[0]:
        x, y, w, h = cv2.boundingRect(c)
        area = cv2.contourArea(c)
        if area < 80 or x <= 1 or y <= 1 or x + w >= x1 - x0 - 1 or y + h >= y1 - y0 - 1 or len(c) < 5:
            continue
        fill = area / (np.pi * cv2.minEnclosingCircle(c)[1] ** 2)
        if fill > 0.6 and (best is None or area > best[1]):
            axes = cv2.fitEllipse(c)[1]
            best = (c, area, min(axes) / max(axes))
    if best is None:
        return None
    return best[0] + [x0, y0], 2 * float(np.sqrt(best[1] / np.pi)), float(best[2])


def check_hole(name):
    S["view"] = "hole"
    found = find_hole(S["image"]) if S["image"] is not None else None
    if not found:
        S["hole_result"] = dict(result="NO HOLE FOUND", detail="Point the camera straight at one hole")
        return
    _, pixels, roundness = found
    wanted = float(S["size"][:-2])
    if name == "scale":
        with open(SCALE_FILE, "w") as f:
            f.write(str(pixels / wanted))
        S["hole_result"] = dict(result="SCALE SET", detail=f"{pixels / wanted:.0f} pixels = 1 mm")
        return
    if not os.path.exists(SCALE_FILE):
        S["hole_result"] = dict(result="NOT READY", detail="Show a correct hole and press Set scale first")
        return
    mm = pixels / float(open(SCALE_FILE).read())
    bad = abs(mm - wanted) > HOLE_TOL or roundness < 0.9
    S["hole_result"] = dict(result="BAD" if bad else "GOOD",
                            detail=f"diameter {mm:.2f} mm (wanted {wanted} +/- {HOLE_TOL}), "
                                   f"roundness {roundness * 100:.0f} %")
    say(f"Hole check: {S['hole_result']['result']}  {S['hole_result']['detail']}")


def camera_jpeg():
    image = S["image"]
    if image is None:
        return None
    view = image.copy()
    x0, y0, x1, y1 = bit_check.box_of(view)
    cv2.rectangle(view, (x0, y0), (x1, y1), (0, 200, 0), 1)
    if S["view"] == "hole":
        hole = find_hole(image)
        if hole:
            cv2.drawContours(view, [hole[0]], -1, (0, 0, 255), 2)
        return cv2.imencode(".jpg", view)[1].tobytes()
    found, _ = bit_check.measure(image)
    if found:
        edges, _h = cv2.findContours(found["mask"].astype(np.uint8), cv2.RETR_EXTERNAL,
                                     cv2.CHAIN_APPROX_SIMPLE)
        cv2.drawContours(view, edges, -1, (0, 0, 255), 1, offset=(x0, y0))
    return cv2.imencode(".jpg", view)[1].tobytes()


def health_of(recent):
    """Health index and holes left, from D/limit of the holes since the bit was last changed."""
    if len(recent) < 3:
        return None, "Measuring", "needs a few checked holes"
    x = np.array([h["d"] / h["limit"] for h in recent])
    now = float(np.median(x[-5:]))
    health = int(round(float(np.interp(now, [0.5, 1, 3], [100, 40, 0]))))
    if now >= 1:
        return health, "Replace now", "vibration has crossed the healthy limit"
    y = x[-40:]
    if len(y) < 12:
        return health, "Measuring", f"trend needs 12 holes, have {len(y)}"
    i, j = np.triu_indices(len(y), 6)
    slopes = (y[j] - y[i]) / (j - i)
    low, mid, high = np.percentile(slopes, [25, 50, 75])
    if mid < 0.004 or (slopes > 0).mean() < 0.65:
        return health, "No wear trend", "stable so far, so no end point can be predicted"
    left = (1 - now) / mid
    if left > 500:
        return health, "500+ holes", "wear is very slow"
    most = f"{(1 - now) / low:.0f}" if low > 0.002 else "many more"
    return health, f"~{left:.0f} holes", f"likely {(1 - now) / high:.0f} to {most}, if the trend continues"


WORDS = {'No data from the sensor board.': 'NO DATA', 'Still learning what': 'LEARNING', 'Ready. Waiting': 'READY', 'Normal drilling.': 'NORMAL', 'One odd hole': 'ODD HOLE', 'Abnormal:': 'ABNORMAL', 'Sudden failure': 'BROKEN', 'Tool fault': 'DAMAGED', 'A single high point': 'ONE BLIP', 'No sign of wear': 'NO WEAR', 'No current reading': 'NO DATA', 'Motor load change is too small': 'TOO SMALL', 'Motor works harder': 'HIGH LOAD', 'Very little load': 'NO LOAD', 'Motor load is normal': 'NORMAL', 'No temperature': 'NO DATA', 'Air near the drill': 'WARMING', 'Temperature is steady': 'STEADY', 'Starting temperature': 'MEASURING', 'Temperature rising': 'RISING', 'No microphone': 'NO MIC', 'Listening to the healthy': 'LEARNING', 'Drilling is hardly louder': 'TOO FAINT', 'Waiting for the next': 'READY', 'Much louder': 'LOUD', 'Much quieter': 'QUIET', 'Sound matches': 'NORMAL'}


def inferences(m, holes, online, status, level):
    def t(text, lvl):
        word = next((w for start, w in WORDS.items() if text.startswith(start)), "")
        return dict(word=word, text=text, level=lvl)
    out = {}
    last = holes[-1] if holes else None
    if not online:
        out["vib"] = out["wear"] = t("No data from the sensor board.", -1)
    elif m is None or m.model is None:
        out["vib"] = out["wear"] = t("Still learning what a healthy bit feels like.", -1)
    elif not last:
        out["vib"] = out["wear"] = t("Ready. Waiting for the first hole.", -1)
    else:
        name = MEANING.get(last["feature"], last["feature"])
        if last["state"] == "ok":
            out["vib"] = t("Normal drilling. Differences are within healthy variation.", 0)
        elif last["state"].startswith("watch"):
            out["vib"] = t(f"One odd hole: {name} changed. Could be normal variation, watching.", 1)
        else:
            out["vib"] = t(f"Abnormal: {name} is far from healthy (strength {last['ratio']} x normal).",
                           3 if last["state"].startswith("POSSIBLE") else 2)
        recent = holes[S["since"]:][-5:]
        over = sum(h["d"] > h["limit"] for h in recent)
        if level == 3:
            out["wear"] = t("Sudden failure pattern: likely breakage.", 3)
        elif level == 2:
            out["wear"] = t(f"Tool fault: {over} of the last {len(recent)} holes are beyond the limit.", 2)
        elif over:
            out["wear"] = t("A single high point is not treated as failure.", 1)
        else:
            out["wear"] = t("No sign of wear or breakage.", 0)
    ratio = last["current"] if last else ""
    if S["mv"] is None or not online:
        out["current"] = t("No current reading.", -1)
    elif m is None or m.rise is None or abs(m.rise) < 0.03 or ratio == "":
        out["current"] = t("Motor load change is too small or not yet known, so current is not used.", -1)
    elif ratio > 1.3:
        out["current"] = t(f"Motor works harder than normal ({ratio} x): a blunt or jamming bit.", 2)
    elif ratio < 0.5:
        out["current"] = t(f"Very little load ({ratio} x): broken bit, or nothing being cut.", 2)
    else:
        out["current"] = t(f"Motor load is normal ({ratio} x).", 0)
    heard = last.get("sound") if last else None
    idle = float(np.median(S["snd_idle"])) if S["snd_idle"] else 0
    if not S["snd"] or time.time() - S["snd"][-1][0] > 2:
        out["mic"] = t("No microphone signal.", -1)
    elif len(S["snd_ref"]) < 10:
        out["mic"] = t(f"Listening to the healthy bit: {len(S['snd_ref'])} of 10 holes.", -1)
    elif np.median(S["snd_ref"]) < 1.5 * idle:
        out["mic"] = t("Drilling is hardly louder than the background, so sound is not used.", -1)
    elif heard is None:
        out["mic"] = t("Waiting for the next hole.", -1)
    elif heard > 1.6:
        out["mic"] = t(f"Much louder than a healthy bit ({heard} x): rubbing, squeal or a crack.", 2)
    elif heard < 0.5:
        out["mic"] = t(f"Much quieter than normal ({heard} x): the bit may not be cutting.", 2)
    else:
        out["mic"] = t(f"Sound matches a healthy bit ({heard} x).", 0)
    if S["temp"] is None or not online:
        out["temp"] = t("No temperature reading.", -1)
    elif temperature_facts() is None:
        out["temp"] = t("Starting temperature is being measured.", -1)
    else:
        rise, rate = temperature_facts()
        if rise >= 5:
            out["temp"] = t(f"Air near the drill has warmed {rise:.0f} C. Check cooling.", 1)
        elif rate is not None and rate >= 1.0 and rise >= 1:
            out["temp"] = t(f"Temperature rising {rate:.1f} C per minute.", 1)
        else:
            out["temp"] = t("Temperature is steady.", 0)
    return out


def snapshot():
    with lock:
        m, now = S["monitor"], time.time()
        online = now - S["seen"] < 2
        wave = S["wave"]
        points = [round(float(c.max()), 4) for c in np.array_split(wave, 300)] if len(wave) >= 300 else []
        learned = None if m is None else (m.learn if m.model is not None else len(m.table))
        missing = bool(m and m.missing_told)
        last = S["holes"][-1] if S["holes"] else None
        if not online:
            status, level = "SENSOR OFFLINE", -1
        elif S["alarm"]:
            status, level = S["alarm"]["text"], S["alarm"]["level"]
        elif missing:
            status, level = "NO HOLE SEEN: CHECK THE BIT", 3
        elif m is None:
            status, level = S["note"] or "STARTING", -1
        elif m.model is None:
            status, level = f"LEARNING HEALTHY BIT  {len(m.table)} / {m.learn}", -1
        elif last and last["state"].startswith("watch"):
            status, level = "WATCH", 1
        else:
            status, level = "HEALTHY", 0
        idle = float(np.median(m.idle_amps)) if m and m.idle_amps else None
        amps = m.amps[-1][1] - idle if m and m.amps and idle is not None else None
        recent = S["holes"][S["since"]:]
        stress, parts = stress_of(recent)
        facts = temperature_facts()
        health, life, why = health_of(recent)
        if level == 3:
            health, life, why = 0, "Replace now", "sudden failure detected"
        elif level == 2 and health is not None:       # an open alarm must not look healthy
            health, life, why = min(health, 40), "Replace now", "damage alarm is open"
        usual = getattr(m, "usual", 1.0) if m else 1.0
        quiet = (m.count - m.starts[-1]) / 1000 if m and m.starts else None
        if not online:
            job, jl = "NO SIGNAL", -1
        elif m and m.hole:
            job, jl = "DRILLING NOW", 0
        elif quiet is not None and quiet < max(5, 2.5 * usual):
            job, jl = "JOB RUNNING", 0
        else:
            job, jl = "NOT DRILLING", 1
        bad = [h for h in recent if h["state"].startswith(("DAMAGE", "POSSIBLE"))]
        affected = None
        if bad:
            affected = f"Check holes #{bad[0]['n']} to #{recent[-1]['n']}"
        action = {3: "Stop now. Replace bit.", 2: "Stop and inspect bit.", 1: "Watch next holes.",
                  0: "Keep drilling.", -1: "Please wait."}[level]
        rate = 60 / usual if m and m.model is not None and usual > 0 else None
        mic_wave, mic_level = sound_view()
        faults = sum(h["state"].startswith(("DAMAGE", "POSSIBLE")) for h in S["holes"])
        return dict(stress=stress, parts=parts, trise=None if not facts else round(facts[0], 1),
                    trate=None if not facts or facts[1] is None else round(facts[1], 1), dose=round(S["dose"], 1),
                    learn=detect.LEARN, faults=faults, learning=None if m is None or m.model is not None else len(m.table), mic=mic_wave, miclevel=mic_level, demo=DEMO, online=online, camera=now - S["cam_seen"] < 3, rate=round(S["rate"]),
                    status=status, level=level, action=action, affected=affected, alarm=S["alarm"],
                    job=job, joblevel=jl, ago=None if quiet is None else round(quiet, 1),
                    pace=None if rate is None else round(rate),
                    health=health, life=life, lifewhy=why, infer=inferences(m, S["holes"], online, status, level),
                    drilling=bool(m and m.hole) and online, holes=S["holes"][-60:], wave=points,
                    vib=round(float(wave[-100:].std() if len(wave) else 0), 4), temp=S["temp"],
                    mv=None if S["mv"] is None else round(float(S["mv"])),
                    amps=None if amps is None else round(float(amps), 3), hist=S["hist"],
                    size=S["size"], refs=len(references()[1]), need=bit_check.NEED, bit=S["bit"],
                    view=S["view"], hole=S["hole_result"], messages=S["messages"][-14:][::-1])


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Drill Twin</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
@font-face{font-family:BB;src:url(data:font/woff2;base64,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) format("woff2")}
*{box-sizing:border-box;margin:0}html,body{background:#111113}
body{color:#ececee;font:13px/1.4 "Segoe UI",system-ui,sans-serif;display:flex;min-height:100vh}
nav{width:188px;background:#19191c;padding:18px 12px;display:flex;flex-direction:column;gap:6px;position:sticky;top:0;height:100vh;flex:none}
.logo{font:30px BB,sans-serif;letter-spacing:.08em;margin:0 8px 14px}.logo b{color:#d9694c;font-weight:400}
nav button{all:unset;cursor:pointer;padding:9px 12px;border-radius:10px;color:#9a9aa2}nav button:hover{background:#232327;color:#fff}
nav button.on{background:#2a2a2f;color:#fff;box-shadow:inset 3px 0 #d9694c}nav .gap{flex:1}
nav a{color:#9a9aa2;text-decoration:none;padding:9px 12px}.stat{padding:2px 12px;color:#77777f;font-size:12px}
main{flex:1;padding:16px;min-width:0}.page{display:none}.page.on{display:block}
.card{background:#1c1c1f;border:1px solid #27272b;border-radius:16px;padding:14px;min-width:0}
.head{display:flex;justify-content:space-between;color:#9a9aa2;font-size:12px;margin-bottom:6px}.head small{color:#6e6e76}
.kpis{display:grid;grid-template-columns:1.5fr 1fr 1fr 1fr 1fr;gap:12px;margin-bottom:12px}
.num{font:46px/1 BB,sans-serif;letter-spacing:.03em;white-space:nowrap}.lab{color:#9a9aa2;font-size:12px}
#c4{background:#2a2a2f;transition:background .3s;display:flex;flex-direction:column;justify-content:center}
#c4 .num{font-size:52px}#c4 .lab{color:#fff;opacity:.85;font-size:15px}
#c4 button{margin-top:6px;align-self:flex-start}
.cols{display:grid;grid-template-columns:minmax(0,2.3fr) minmax(0,1fr);gap:12px}.stack{display:flex;flex-direction:column;gap:12px}
.signals{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.sig .body{display:grid;grid-template-columns:minmax(0,1fr) 108px;gap:8px;align-items:center}
.verdict{text-align:center}.verdict i{display:inline-block;width:12px;height:12px;border-radius:50%;background:currentColor;box-shadow:0 0 14px currentColor}
.bar{height:10px;background:#2c2c31;border-radius:9px;overflow:hidden;margin:8px 0}.bar i{display:block;height:100%;border-radius:9px;transition:width .4s}
.verdict{color:#6fb7ff}.word{font:30px/1 BB,sans-serif;letter-spacing:.05em;margin-top:6px}
canvas{width:100%;height:116px;display:block}
.gauge{position:relative;text-align:center}.gauge svg{width:100%;display:block}.gauge .dial{position:relative}.gauge .num{position:absolute;left:0;right:0;top:36%;font-size:clamp(64px,7vw,120px)}.gauge .head span{font-size:18px;color:#fff}
img{width:100%;border-radius:12px;background:#000;object-fit:contain;display:block}
#mini{height:180px;cursor:pointer}#cam{height:460px}
.row{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:10px}
button.b,select{background:#2a2a2f;color:#ececee;border:0;border-radius:10px;padding:8px 14px;cursor:pointer;font:inherit}
button.b:hover{background:#d9694c}
.camres{display:flex;gap:12px;margin-top:8px}.camres>div{flex:1;text-align:center}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:7px;border-bottom:1px solid #2a2a2f}th{color:#77777f;font-weight:500}
#log{font:12px/1.8 Consolas,monospace;color:#8a8a92;white-space:pre-wrap;max-height:320px;overflow:auto}
@media(max-width:1100px){.kpis{grid-template-columns:1fr 1fr}.cols,.signals{grid-template-columns:1fr}nav{width:120px}}
</style></head><body>
<nav><div class="logo">DRILL<b>TWIN</b></div>
<button class="tab on" data-p="home">Overview</button><button class="tab" data-p="camera">Camera</button><button class="tab" data-p="history">History</button>
<div class="gap"></div><button id="sound">Sound off</button><button onclick="act('relearn')">Relearn</button><a href="/report">Download report</a>
<div class="stat">Sensor <b id="son"></b></div><div class="stat">Camera <b id="con"></b></div><div class="stat"><span id="rate">0</span> samples/s</div><div class="stat" id="src"></div></nav>
<main><section class="page on" id="home">
<div class="kpis">
 <div class="card" id="c4"><div class="num" id="status">...</div><div class="lab" id="action"></div><div class="lab" id="affected"></div><button class="b" id="ack" onclick="act('ack')" hidden>Checked / replaced</button></div>
 <div class="card"><div class="lab">Life left</div><div class="num" id="life">-</div><div class="lab" id="lifewhy"></div></div>
 <div class="card"><div class="lab">Job</div><div class="num" id="job">-</div><div class="lab" id="jobinfo"></div></div>
 <div class="card"><div class="lab">Holes checked</div><div class="num" id="count">0</div><div class="lab" id="pace"></div></div>
 <div class="card"><div class="lab">Faulty holes</div><div class="num" id="faults">0</div><div class="lab">flagged so far</div></div>
</div>
<div class="cols"><div class="stack"><div class="signals"><div class="card sig" id="bvib"><div class="head"><span>Vibration</span><small id="vib"></small></div>
 <div class="body"><canvas id="wave"></canvas><div class="verdict"><i></i><div class="word" id="ivib">-</div></div></div></div><div class="card sig" id="bmic"><div class="head"><span>Sound</span><small id="miclev"></small></div>
 <div class="body"><canvas id="micw"></canvas><div class="verdict"><i></i><div class="word" id="imic">-</div></div></div></div><div class="card sig" id="bcurrent"><div class="head"><span>Motor current</span><small id="mv"></small></div>
 <div class="body"><canvas id="cur"></canvas><div class="verdict"><i></i><div class="word" id="icurrent">-</div></div></div></div><div class="card sig" id="btemp"><div class="head"><span>Temperature</span><small id="temp"></small></div>
 <div class="body"><canvas id="tmp"></canvas><div class="verdict"><i></i><div class="word" id="itemp">-</div></div></div></div></div>
<div class="card sig" id="bwear"><div class="head"><span>Wear per hole</span><small>dashed line = limit</small></div><div class="body"><canvas id="score"></canvas><div class="verdict"><i></i><div class="word" id="iwear">-</div></div></div></div></div>
<div class="stack">
 <div class="card gauge"><div class="head"><span>Bit health</span><small>replace at 40%</small></div>
  <div class="dial"><svg viewBox="0 0 200 165"><path d="M37 145a80 80 0 1 1 126 0" fill="none" stroke="#2c2c31" stroke-width="16" stroke-linecap="round"/><path id="arc" d="M37 145a80 80 0 1 1 126 0" fill="none" stroke="#63d297" stroke-width="16" stroke-linecap="round" pathLength="100" stroke-dasharray="0 100"/></svg>
  <div class="num" id="health">-</div></div></div>
 <div class="card" id="stresscard"><div class="head"><span>Stress built up</span><small id="stressinfo"></small></div>
  <div class="num" id="stress">-</div><div class="bar"><i id="sbar"></i></div><div class="lab" id="sparts"></div></div>
 <div class="card"><div class="head"><span>Camera</span><small id="camword"></small></div><img id="mini" alt="no camera" onclick="tab('camera')"></div>
</div></div></section>
<section class="page" id="camera"><div class="cols"><div class="card"><img id="cam" alt="waiting for camera">
 <div class="row"><select id="size" onchange="act('size',this.value)"><option>1.2mm</option><option>1.4mm</option><option>1.6mm</option><option>1.8mm</option></select>
 <button class="b" onclick="act('good')">Save good bit</button><button class="b" onclick="act('check')">Check bit</button><button class="b" onclick="if(confirm('Forget the good photos?'))act('forget')">Forget</button>
 <button class="b" onclick="act('scale')">Set hole scale</button><button class="b" onclick="act('hole')">Check hole</button></div></div>
 <div class="stack"><div class="card sig" id="bbit"><div class="head"><span>Drill bit</span><small id="refs"></small></div><div class="verdict"><i></i><div class="word" id="ibit">-</div><div class="lab" id="dbit"></div></div></div>
 <div class="card sig" id="bhole"><div class="head"><span>Hole size</span></div><div class="verdict"><i></i><div class="word" id="ihole">-</div><div class="lab" id="dhole"></div></div></div></div></div></section>
<section class="page" id="history"><div class="card" style="margin-bottom:12px"><div class="head"><span>Drilling cycles</span></div><table><thead><tr><th>Hole</th><th>Time</th><th>Result</th><th>Strength g</th><th>x normal</th><th>D / limit</th><th>Current check</th></tr></thead><tbody id="rows"></tbody></table></div>
<div class="card"><div class="head"><span>Event log</span></div><div id="log"></div></div></section></main>
<script>
const $=id=>document.getElementById(id), col=l=>l>=2?'#ee5d50':l==1?'#e9a94a':l==0?'#63d297':'#6fb7ff';
const lvl=s=>s.startsWith('POSSIBLE')?3:s.startsWith('DAMAGE')?2:s.startsWith('watch')?1:0;
let audio=null,S=null;
function tab(p){document.querySelectorAll('.page').forEach(e=>e.classList.toggle('on',e.id==p));document.querySelectorAll('.tab').forEach(e=>e.classList.toggle('on',e.dataset.p==p));if(S)draw()}
document.querySelectorAll('.tab').forEach(e=>e.onclick=()=>tab(e.dataset.p));
$('sound').onclick=()=>{if(audio){audio.close();audio=null}else audio=new AudioContext();$('sound').textContent=audio?'Sound on':'Sound off'};
function beep(){if(!audio)return;const o=audio.createOscillator(),g=audio.createGain();o.frequency.value=880;g.gain.value=.08;o.connect(g).connect(audio.destination);o.start();o.stop(audio.currentTime+.18)}
setInterval(()=>{if(S&&S.level>=2){beep();document.title=document.title[0]=='!'?'Drill Twin':'!! STOP'}else document.title='Drill Twin'},900);
function act(n,v){fetch('/do?a='+n+'&v='+(v||''),{method:'POST'})}
function chart(id,vals,o){const c=$(id),r=devicePixelRatio||1,w=c.clientWidth,h=c.clientHeight;if(!w)return;c.width=w*r;c.height=h*r;const x=c.getContext('2d');x.scale(r,r);
 x.strokeStyle='#27272b';for(let i=1;i<4;i++){x.beginPath();x.moveTo(0,h*i/4);x.lineTo(w,h*i/4);x.stroke()}
 if(!vals.length)return;let top=Math.max(o.top,...vals,o.line||0),bot=Math.min(o.bot??0,...vals);top+=(top-bot)*.12;const Y=v=>h-3-(v-bot)/(top-bot)*(h-8);
 if(o.bars){const bw=w/40;vals.slice(-40).forEach((v,i)=>{x.fillStyle=col(o.levels.slice(-40)[i]);x.beginPath();x.roundRect(i*bw+2,Y(v),Math.max(2,bw-4),Math.max(3,h-3-Y(v)),3);x.fill()})}
 else{const line=()=>{x.beginPath();vals.forEach((v,i)=>{const px=i/Math.max(1,vals.length-1)*w;i?x.lineTo(px,Y(v)):x.moveTo(px,Y(v))})};
  line();x.lineTo(w,h);x.lineTo(0,h);const g=x.createLinearGradient(0,0,0,h);g.addColorStop(0,o.color+'55');g.addColorStop(1,o.color+'00');if(!o.nofill){x.fillStyle=g;x.fill()}
  line();x.strokeStyle=o.color;x.lineWidth=1.6;x.stroke()}
 if(o.line){x.setLineDash([5,4]);x.strokeStyle='#8a8a92';x.beginPath();x.moveTo(0,Y(o.line));x.lineTo(w,Y(o.line));x.stroke()}}
function cell(tr,t,color){const d=tr.insertCell();d.textContent=t;if(color)d.style.color=color}
function word(key,w,l,tip){const e=$('i'+key);e.textContent=w;e.parentElement.style.color=col(l);$('b'+key).title=tip||''}
function draw(){const s=S;$('src').textContent=s.demo?'source: demo simulator':'source: live sensors';
 $('son').textContent=s.online?'online':'offline';$('son').style.color=col(s.online?0:2);$('con').textContent=s.camera?'online':'offline';$('con').style.color=col(s.camera?0:2);$('rate').textContent=s.online?s.rate:0;
 const big=!s.online?'OFFLINE':s.level==3?'STOP':s.level==2?'CHECK BIT':s.level==1?'WATCH':s.level==0?'HEALTHY':s.learning!=null?`LEARNING ${s.learning}/${s.learn}`:'STARTING';
 $('status').textContent=big;$('c4').style.background={0:'#2f7d57',1:'#a8742a',2:'#c2553f',3:'#c23b30'}[s.level]||'#2a2a2f';$('action').textContent=s.action;$('affected').textContent=s.affected||'';$('ack').hidden=!(s.level>=2);
 const L=s.life;let life=L,why='';if(L.startsWith('~')){life=L.replace(' holes','');why='holes (estimate)'}else if(L=='No wear trend'){life='STABLE';why='no wear trend'}else if(L=='Measuring'){life='...';why='measuring'}else if(L=='Replace now'){life='REPLACE';why='end of life'}else why='holes (estimate)';
 $('life').textContent=life.replace(' holes','');$('lifewhy').textContent=why;$('life').parentElement.title=s.lifewhy;
 $('job').textContent={'DRILLING NOW':'DRILLING','JOB RUNNING':'RUNNING','NOT DRILLING':'IDLE','NO SIGNAL':'NO SIGNAL'}[s.job];$('job').style.color=col(s.joblevel);$('jobinfo').textContent=s.ago==null?'no hole yet':'last hole '+Math.round(s.ago)+' s ago';
 $('count').textContent=s.holes.length?s.holes.at(-1).n:0;$('pace').textContent=s.pace?s.pace+' holes/min':'';$('faults').textContent=s.faults;$('faults').style.color=col(s.faults?2:0);
 const hl=s.health==null?-1:s.health>70?0:s.health>40?1:2;$('health').textContent=s.health==null?'--':s.health+'%';$('health').style.color=col(hl);$('arc').setAttribute('stroke',col(hl));$('arc').setAttribute('stroke-dasharray',(s.health||0)+' 100');$('arc').style.opacity=s.health?1:0;
 for(const k of ['vib','wear','current','temp','mic']){const f=s.infer[k];word(k,f.word,f.level,f.text)}
 const R={GOOD:0,SAVED:0,'SCALE SET':0,BAD:2};
 for(const [k,r] of [['bit',s.bit],['hole',s.hole]]){word(k,r?r.result:'NOT CHECKED',r?(R[r.result]??1):-1);$('d'+k).textContent=r?r.detail:''}
 $('camword').textContent=s.bit?'bit: '+s.bit.result:'click to inspect';$('refs').textContent=`${s.refs}/${s.need} good photos`;$('size').value=s.size;
 chart('wave',s.wave,{top:.05,color:'#6fb7ff'});const mm=Math.max(2,...s.mic.map(Math.abs));chart('micw',s.mic,{top:mm,bot:-mm,color:'#b79cf5',nofill:1});
 chart('cur',s.hist.map(p=>p[0]),{top:100,bot:-20,color:'#e9a94a'});const t=s.hist.map(p=>p[1]).filter(v=>v!=null);chart('tmp',t,{top:t.length?Math.max(...t)+3:1,bot:t.length?Math.min(...t)-3:0,color:'#ee7d5f'});
 chart('score',s.holes.map(h=>h.d),{top:1,bars:1,levels:s.holes.map(h=>lvl(h.state)),line:s.holes.length?s.holes.at(-1).limit:0});
 $('vib').textContent=s.online?s.vib.toFixed(3)+' g':'';$('miclev').textContent=s.miclevel==null?'':s.miclevel+' %';$('mv').textContent=s.amps==null?'':Math.round(s.amps*1000)+' mA';$('temp').textContent=s.temp==null?'':s.temp.toFixed(1)+' \u00b0C'+(s.trise==null?'':'  ('+(s.trise>=0?'+':'')+s.trise+(s.trate==null?'':', '+(s.trate>=0?'+':'')+s.trate+'/min')+')');
 $('stress').textContent=s.stress+'%';const sl=s.stress<40?0:s.stress<70?1:2;$('stress').style.color=col(sl);$('sbar').style.width=s.stress+'%';$('sbar').style.background=col(sl);$('stressinfo').textContent=['LOW','MEDIUM','HIGH'][sl];
 $('sparts').textContent=`holes ${s.parts.cycles}% . vibration ${s.parts.vibration}% . load ${s.parts.load}% . heat ${s.parts.heat}%`;$('stresscard').title='Weighted mix of holes drilled, vibration trend, motor load and temperature rise since the bit was fitted. Weights and limits are assumptions.';
 $('log').textContent=s.messages.join('\n');const rows=$('rows');rows.innerHTML='';
 s.holes.slice(-15).reverse().forEach(h=>{const tr=rows.insertRow();cell(tr,h.n);cell(tr,h.time.slice(11));cell(tr,h.state,col(lvl(h.state)));cell(tr,h.strength);cell(tr,h.ratio);cell(tr,h.d+' / '+h.limit);cell(tr,h.check)})}
async function poll(){try{S=await(await fetch('/state')).json();draw()}catch(e){$('status').textContent='NOT RUNNING'}setTimeout(poll,250)}
function cam(){const i=new Image();i.onload=()=>{$('cam').src=i.src;$('mini').src=i.src;setTimeout(cam,300)};i.onerror=()=>setTimeout(cam,1500);i.src='/cam.jpg?'+Date.now()}
poll();cam();
</script>
</body></html>"""


class Web(BaseHTTPRequestHandler):
    def reply(self, code, kind, body):
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/":
            self.reply(200, "text/html; charset=utf-8", PAGE.encode())
        elif self.path == "/report" and os.path.exists(detect.LOG):
            with open(detect.LOG, "rb") as f:
                self.reply(200, "text/csv", f.read())
        elif self.path == "/state":
            self.reply(200, "application/json", json.dumps(snapshot()).encode())
        elif self.path.startswith("/cam.jpg") and (jpg := camera_jpeg()):
            self.reply(200, "image/jpeg", jpg)
        else:
            self.reply(404, "text/plain", b"nothing")

    def do_POST(self):
        from urllib.parse import parse_qs, urlparse
        q = parse_qs(urlparse(self.path).query)
        action(q.get("a", [""])[0], q.get("v", [""])[0])
        self.reply(200, "text/plain", b"ok")

    def log_message(self, *a):
        pass


def demo():
    """Made-up readings: 30 healthy holes to learn, some healthy ones, damage, then breakage."""
    r = np.random.default_rng(1)
    hole_no = 0

    TEMP = [29.0]

    def stream(n, amp=0.0, freq=120, current=0.30):
        t = np.arange(n) / 1000
        data = r.normal(0, .01, (n, 3)) + [0, 0, 1]
        if amp:
            data += amp * np.sin(2 * np.pi * freq * t)[:, None] + r.normal(0, amp / 4, (n, 3))
        ta = np.arange(n * 8) / 8000
        sound = r.normal(0, .012, n * 8)
        if amp:
            sound += amp * (np.sin(2 * np.pi * 700 * ta) + .5 * np.sin(2 * np.pi * (2900 if freq > 200 else 1400) * ta)
                            + r.normal(0, .5, n * 8)) * (0.45 + 1.2 * max(current - .6, 0))
        sound = (np.clip(sound, -1, 1) * 32767).astype(np.int16)
        for i in range(0, n, 20):
            feed_audio(sound[i * 8:(i + 20) * 8])
            mv = (2.5 + .185 * (current + r.normal(0, .004))) * 1000 / detect.DIVIDER
            feed(data[i:i + 20], [(mv, TEMP[0] + r.normal(0, .12))])
            time.sleep(0.02 / (2 if S["monitor"] is None or S["monitor"].model is None else 1))

    def bit_picture():
        a = np.full((480, 640, 3), 212, np.uint8)
        hw = lambda y: min(18 + 3 * np.sin((y - 110) / 18), (y - 110) * 1.6 + 1)
        ys = range(110, 480)
        pts = [[320 - hw(y), y] for y in ys] + [[320 + hw(y), y] for y in reversed(ys)]
        cv2.fillPoly(a, [np.array(pts, np.int32)], (40, 40, 40))
        S["image"], S["cam_seen"] = a, time.time()

    while True:
        bit_picture()
        stream(3200 if S["monitor"] is None else 700)
        hole_no += 1
        learning = S["monitor"] is None or S["monitor"].model is None
        if learning:
            hole_no = 0
        phase = 0 if learning else hole_no % 45
        if phase == 0 and hole_no > 1:
            action("ack", "")                       # the operator fits a new bit
        if phase >= 42:
            stream(300, 0.9, 260, 0.75)             # sudden breakage
        else:
            worn = max(0, phase - 10)               # slow wear after 10 healthy holes
            TEMP[0] += (29.0 + 0.18 * worn - TEMP[0]) * 0.15    # the air warms as the bit wears
            stream(300, 0.2 * r.uniform(.99, 1.01) * (1 + .006 * worn), 120, 0.60 + .006 * worn)


def main():
    server = ThreadingHTTPServer(("127.0.0.1", 8000), Web)
    for job in ([demo] if DEMO else [read_sensors, read_camera]):
        threading.Thread(target=job, daemon=True).start()
    print("Dashboard: http://127.0.0.1:8000   (Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:
        webbrowser.open("http://127.0.0.1:8000")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
