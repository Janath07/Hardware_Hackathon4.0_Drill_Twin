"""Drill monitor. Just run this file and answer the questions."""
import os, struct, time
import numpy as np

MAGIC = b"\xa5\x5a"
MAX_LEN = 1024

def parse(buf):
    """Take complete frames out of a bytearray; return [(type, millis, payload)]."""
    frames = []
    while True:
        i = buf.find(MAGIC)
        if i < 0:
            del buf[:-1]
            return frames
        del buf[:i]
        if len(buf) < 9:
            return frames
        kind, n, ms = struct.unpack_from("<cHI", buf, 2)
        if kind not in (b"A", b"V", b"C", b"R") or n > MAX_LEN:
            del buf[:2]          # false sync, look for the next one
            continue
        if len(buf) < 9 + n:
            return frames
        frames.append((kind.decode(), ms, bytes(buf[9:9 + n])))
        del buf[:9 + n]

def decode(frames):
    join = lambda k: b"".join(p for t, _, p in frames if t == k)
    rpm = [(ms, struct.unpack("<I", p)[0]) for t, ms, p in frames if t == "R"]
    return dict(
        audio=np.frombuffer(join("A"), "<i2"),                       # 16 kHz
        accel=np.frombuffer(join("V"), ">i2").reshape(-1, 3) / 4096, # g, 1 kHz
        current_mv=np.frombuffer(join("C"), "<u2"),                  # 1 kHz
        hall=np.array(rpm).reshape(-1, 2),                           # (ms, pulses)
    )

LABELS = ["idle", "healthy", "worn", "chipped", "broken"]

def pick(title, options):
    print("\n" + title)
    for i, o in enumerate(options, 1):
        print(f"  {i}. {o}")
    while True:
        c = input("Type a number and press Enter: ").strip()
        if c.isdigit() and 1 <= int(c) <= len(options):
            return int(c) - 1

def record(port, label, seconds):
    import serial
    buf, frames = bytearray(), []
    with serial.Serial(port, 921600, timeout=0.1) as s:
        s.reset_input_buffer()
        end = time.time() + seconds
        while time.time() < end:
            buf += s.read(4096)
            frames += parse(buf)

    d = decode(frames)
    os.makedirs("data", exist_ok=True)
    path = f"data/{label}_{time.strftime('%d_%H%M%S')}.npz"
    np.savez_compressed(path, label=label, **d)
    print("\nSaved", path)
    for name, rate in (("audio", 16000), ("accel", 1000), ("current_mv", 1000)):
        got, want = len(d[name]), int(rate * seconds)
        print(f"  {name}: {got} of about {want}", "OK" if got > 0.9 * want else "<-- PROBLEM")

# ---------- Bit images, step 2: grey + crop ----------
SIZES = ["1.2mm", "1.4mm", "1.6mm", "1.8mm"]

def list_images(folder):
    """Photos whose names start with healthy or faulty."""
    if not os.path.isdir(folder):
        return []
    return sorted(f for f in os.listdir(folder)
                  if f.lower().startswith(("healthy", "faulty"))
                  and f.lower().endswith((".jpg", ".jpeg", ".png", ".webp", ".bmp")))

def to_grey(path):
    import cv2
    img = cv2.imread(path)                       # load the photo
    if img is None:
        raise ValueError("cannot open " + path)
    return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)  # colour -> grey

def crop(grey, box):
    x, y, w, h = box
    return grey[y:y + h, x:x + w]                # rows first, then columns

# ---------- Bit images, step 3: separate bit from a plain light background ----------
def separate(grey):
    import cv2
    smooth = cv2.GaussianBlur(grey, (5, 5), 0)       # remove speckle noise
    edge = np.concatenate([smooth[:, 0], smooth[:, -1]])  # left and right borders
    cut = float(np.median(edge)) - 12                     # a bit darker than the paper
    _, mask = cv2.threshold(smooth, cut, 255, cv2.THRESH_BINARY_INV)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))  # fill gaps
    outlines, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    clean = np.zeros_like(mask)
    if outlines:                                     # keep only the biggest shape, filled
        cv2.drawContours(clean, [max(outlines, key=cv2.contourArea)], -1, 255, -1)
    return clean

def prepare_images():
    import cv2
    done = 0
    for size in SIZES:
        os.makedirs(f"images/{size}", exist_ok=True)
        files = list_images(f"images/{size}")
        if not files:
            print(f"{size}: no photos yet in images/{size}")
        for f in files:
            grey = to_grey(f"images/{size}/{f}")
            scale = min(1.0, 800 / max(grey.shape))  # fit large photos on screen
            grey = cv2.resize(grey, None, fx=scale, fy=scale)
            print(f"{size} {f}: drag a box around the bit, then press Enter")
            box = cv2.selectROI("crop", grey)
            cv2.destroyAllWindows()
            if box[2] == 0 or box[3] == 0:
                print("  no box drawn, skipped")
                continue
            os.makedirs(f"output/{size}", exist_ok=True)
            out = f"output/{size}/{os.path.splitext(f)[0]}_grey.png"
            piece = crop(grey, box)
            cv2.imwrite(out, piece)
            cv2.imwrite(out.replace("_grey", "_mask"), separate(piece))
            done += 1
    print(f"Saved {done} cropped images in the output folder")

def record_menu():
    from serial.tools import list_ports
    ports = list(list_ports.comports())
    if not ports:
        print("No board found. Plug in the ESP32 and try again.")
        return
    port = ports[pick("Which one is your board?", [p.description for p in ports])].device
    while True:
        i = pick("What are you recording?", LABELS + ["back"])
        if i == len(LABELS):
            return
        input("Get the drill ready, then press Enter to record 30 seconds...")
        try:
            record(port, LABELS[i], 30)
        except Exception as e:
            print("Could not record:", e, "\nClose the Arduino Serial Monitor and try again.")

# ---------- Vibration model, step 1: look at the signal ----------
# ---------- Simulator. Every value here is an ASSUMPTION unless marked physics ----------
SIM = dict(
    idle_noise=0.012,     # g, sensor noise + quiet spindle
    idle_tone=0.015,      # g, imbalance at rotation frequency
    cut_noise=0.10,       # g, broadband cutting vibration for a 1.2 mm bit
    lip_tone=0.05,        # g, at 2 x rotation frequency (physics: a twist drill has 2 lips)
    resonance_hz=210,     # mounting resonance, differs on every machine
    resonance=0.06,       # g
    size_power=1.0,       # vibration grows as (diameter / 1.2) ** size_power
    hole_spread=0.10,     # normal hole-to-hole variation (10 %)
    wear_gain=0.8,        # fully worn bit shakes 80 % more
    chip_hit=0.35,        # g, extra knock once per turn from a chipped lip
)

def simulate(kind, size_mm, rpm, seed, holes=30):
    """kind: healthy, worn (gradual), chipped (from hole 11), broken (from hole 16)."""
    rng, fs = np.random.default_rng(seed), 1000
    t = np.arange(holes * 2 * fs) / fs                         # one hole every 2 s
    fr, scale = rpm / 60, (size_mm / 1.2) ** SIM["size_power"]  # fr = RPM / 60 is physics
    accel = rng.normal(0, SIM["idle_noise"], (len(t), 3))
    accel += SIM["idle_tone"] * np.sin(2 * np.pi * fr * t)[:, None]
    current = 1670 + rng.normal(0, 6, len(t))
    loud = np.full(holes * 2 * 16000, 200.0)
    for h in range(holes):
        if kind == "broken" and h >= 15:
            break                                               # no cutting after the snap
        a = int((2 * h + 0.8 + rng.uniform(-0.03, 0.03)) * fs)
        n = int(rng.uniform(0.37, 0.43) * fs)                   # about 0.4 s per hole
        u = np.arange(n) / fs
        ramp = np.minimum(1, np.minimum(u, u[::-1]) / 0.05)     # gentle entry and exit
        level = scale * rng.lognormal(0, SIM["hole_spread"])
        wear = h / (holes - 1) if kind == "worn" else 0
        level *= 1 + SIM["wear_gain"] * wear
        for axis, share in enumerate((1.0, 0.8, 0.6)):
            noise = rng.normal(0, SIM["cut_noise"] * (1 + 0.5 * wear), n)
            tone = SIM["lip_tone"] * rng.uniform(0.8, 1.2) * np.sin(4 * np.pi * fr * u + rng.uniform(0, 6.3))
            ring = SIM["resonance"] * rng.uniform(0.7, 1.3) * np.sin(2 * np.pi * SIM["resonance_hz"] * u + rng.uniform(0, 6.3))
            sig = noise + tone + ring
            if kind == "chipped" and h >= 10:
                for start in np.arange(0, n / fs, 1 / fr):      # one knock per turn
                    i = int(start * fs)
                    k = np.arange(min(15, n - i)) / fs
                    sig[i:i + len(k)] += SIM["chip_hit"] * rng.uniform(0.6, 1.4) * np.exp(-k / 0.003) * np.cos(2 * np.pi * SIM["resonance_hz"] * k)
            accel[a:a + n, axis] += share * level * ramp * sig
        current[a:a + n] += 60 * scale * (1 + wear) * ramp
        loud[a * 16:(a + n) * 16] = 1500 * level
    accel[:, 2] += 1                                             # gravity
    accel = np.clip(np.round(accel * 4096) / 4096, -8, 8)        # MPU6050 steps at +/-8 g
    return dict(label=kind, accel=accel, audio=rng.normal(0, loud).astype(np.int16),
                current_mv=current.astype(np.uint16), hall=np.zeros((0, 2)))

TRAIN_SETS = 30                                   # healthy training recordings per size
SIM_RUNS = [(f"healthy_{i:02d}", "healthy", 100 + i) for i in range(1, TRAIN_SETS + 1)] + [
    ("healthy_test", "healthy", 3), ("worn", "worn", 4), ("chipped", "chipped", 5), ("broken", "broken", 6)]

def make_practice_data():
    text = input("Spindle RPM (press Enter to assume 10000): ").strip()
    rpm = float(text) if text.isdigit() else 10000.0
    os.makedirs("data", exist_ok=True)
    for size in SIZES:
        mm = float(size[:-2])
        for name, kind, seed in SIM_RUNS:
            np.savez_compressed(f"data/sim_{size}_{name}.npz",
                                **simulate(kind, mm, rpm, seed + int(mm * 1000)))
        print(f"{size}: made {len(SIM_RUNS)} SIMULATED files at {rpm:.0f} RPM")

def plot_recording(path):
    import matplotlib.pyplot as plt
    d = np.load(path)
    fig, ax = plt.subplots(3, 1, figsize=(10, 7), sharex=True)
    signals = [("Sound", d["audio"], 16000),
               ("Vibration, z axis (g)", d["accel"][:, 2] - d["accel"][:, 2].mean(), 1000),
               ("Current sensor (mV)", d["current_mv"], 1000)]
    for a, (title, y, rate) in zip(ax, signals):
        a.plot(np.arange(len(y)) / rate, y, linewidth=0.6)
        a.set_title(title)
    ax[2].set_xlabel("time (seconds)")
    fig.suptitle(os.path.basename(path))
    fig.tight_layout()
    fig.savefig(path.replace(".npz", ".png"))
    plt.show()

def look_menu():
    files = sorted(f for f in os.listdir("data") if f.endswith(".npz")) if os.path.isdir("data") else []
    if not files:
        print("No recordings yet. Make practice data first.")
        return
    plot_recording("data/" + files[pick("Which recording?", files)])

# ---------- Vibration model: features, training, checking ----------
FS = 1000                      # accelerometer samples per second
NAMES = ["RMS", "crest factor", "kurtosis", "energy d1", "energy d2", "energy d3",
         "energy a3", "detail kurtosis", "spectral centroid", "rotation tone"]
LOG_FEATURES = [3, 4, 5, 6, 9]

def find_holes(accel):
    """Return (start, end) sample numbers of each hole, from vibration strength."""
    w = 20                                                  # 20 ms windows
    blocks = accel[:len(accel) // w * w].reshape(-1, w, 3)
    rms = np.sqrt(((blocks - blocks.mean(1, keepdims=True)) ** 2).sum(2).mean(1))
    quiet = rms[rms <= np.percentile(rms, 40)]              # spindle running, not drilling
    m0 = np.median(quiet)
    s0 = 1.4826 * np.median(np.abs(quiet - m0))
    high, low = max(m0 + 5 * s0, 2 * m0), max(m0 + 2 * s0, 1.5 * m0)
    holes, start = [], None
    for i, v in enumerate(np.append(rms, 0)):
        if start is None and v > high:
            start = i
        elif start is not None and v < low:
            if i - start >= 3:                              # ignore bumps under 60 ms
                holes.append((start * w, i * w))
            start = None
    return holes

def kurtosis(x):
    x = x - x.mean(0)
    return (x ** 4).mean(0) / ((x ** 2).mean(0) ** 2 + 1e-20)

def features(seg, rpm):
    import pywt
    x = seg - seg.mean(0)                                    # removes gravity
    mag = np.sqrt((x ** 2).sum(1))
    rms = np.sqrt((mag ** 2).mean())
    a3, d3, d2, d1 = pywt.wavedec(x, "db4", level=3, axis=0)
    energy = [np.log((c ** 2).sum(1).mean() + 1e-12) for c in (d1, d2, d3, a3)]
    detail_k = max(kurtosis(d1).max(), kurtosis(d2).max())
    power = (np.abs(np.fft.rfft(x * np.hanning(len(x))[:, None], 1024, axis=0)) ** 2).sum(1)
    freq = np.fft.rfftfreq(1024, 1 / FS)
    centroid = (freq * power).sum() / (power.sum() + 1e-20)
    tone = 0.0                                               # unused when RPM is unknown
    fr = rpm / 60
    if 0 < fr <= 260:
        band = (freq > 0.95 * fr) & (freq < 1.05 * fr)
        tone = np.log(power[band].max() / len(x) + 1e-12)
    return np.array([rms, mag.max() / rms, kurtosis(x).max(), *energy, detail_k, centroid, tone])

def hole_table(path, rpm):
    accel = np.load(path)["accel"]
    holes = find_holes(accel)
    return holes, np.array([features(accel[a:b], rpm) for a, b in holes]).reshape(-1, len(NAMES))

def fit(tables):
    """Learn mean and spread from 70% of healthy holes, set the threshold on the other 30%."""
    X = np.vstack(tables)
    if len(X) < 10:
        raise ValueError(f"only {len(X)} healthy holes found, need at least 10")
    held = np.arange(len(X)) % 10 >= 7
    mu = X[~held].mean(0)
    floor = 0.05 * np.abs(mu) + 1e-6                         # smallest spread we believe
    floor[LOG_FEATURES] = 0.1
    sd = np.maximum(X[~held].std(0, ddof=1), floor)
    worst = np.percentile(np.abs((X[held] - mu) / sd).max(1), 99)  # ignore rare freaks
    return mu, sd, max(3.5, 1.1 * worst)

def judge(holes, X, mu, sd, limit, length):
    """One line per hole, using the 2-of-3 rule, plus a check for missing holes."""
    lines, flags = [], []
    for n, ((a, b), x) in enumerate(zip(holes, X), 1):
        z = (x - mu) / sd
        worst = int(np.abs(z).argmax())
        d = abs(z[worst])
        flags.append(d > limit)
        state = "ok"
        if d > 3 * limit or sum(flags[-3:]) >= 2:
            state = "ALERT"
        elif flags[-1]:
            state = "watch"
        lines.append((n, a / FS, d, state, f"{NAMES[worst]} z={z[worst]:+.1f}"))
    missing = None
    starts = [a for a, _ in holes]
    if len(starts) >= 3:
        gaps = np.diff(starts + [length])                    # includes the end of the file
        usual = np.median(np.diff(starts))
        late = np.flatnonzero(gaps > 1.7 * usual)
        if len(late):
            missing = (starts[late[0]] + usual) / FS
    return lines, missing

def choose_files(title):
    files = sorted(f for f in os.listdir("data") if f.endswith(".npz")) if os.path.isdir("data") else []
    if not files:
        print("No recordings yet.")
        return []
    print("\n" + title)
    for i, f in enumerate(files, 1):
        print(f"  {i}. {f}")
    answer = input("Numbers, separated by commas: ")
    return ["data/" + files[int(c) - 1] for c in answer.replace(" ", "").split(",")
            if c.isdigit() and 1 <= int(c) <= len(files)]

def train_menu():
    how = pick("Train on what?", ["All simulated healthy sets for one size", "Recordings I choose"])
    if how == 0:
        size = SIZES[pick("Which bit size?", SIZES)]
        files = [f"data/sim_{size}_healthy_{i:02d}.npz" for i in range(1, TRAIN_SETS + 1)]
        files = [f for f in files if os.path.exists(f)]
        if not files:
            print("Make simulated data first.")
    else:
        files = choose_files("Which HEALTHY recordings (same bit size and setup)?")
    if not files:
        return
    if any("healthy" not in os.path.basename(f) for f in files):
        print("Stopped: train only on files with 'healthy' in the name.")
        return
    name = input("Profile name, for example cnc1_1.2mm: ").strip()
    name = "".join(c for c in name if c.isalnum() or c in "._-")
    if not name:
        print("A profile needs a name.")
        return
    text = input("Spindle RPM (press Enter if unknown): ").strip()
    rpm = float(text) if text.isdigit() else 0.0
    try:
        tables = [hole_table(f, rpm)[1] for f in files]
        mu, sd, limit = fit(tables)
    except ValueError as e:
        print("Cannot train:", e)
        return
    os.makedirs("profiles", exist_ok=True)
    np.savez(f"profiles/{name}.npz", mu=mu, sd=sd, limit=limit, rpm=rpm)
    print(f"Trained on {sum(map(len, tables))} holes. Threshold = {limit:.1f}. Saved profile {name}")

def check_menu():
    names = sorted(f[:-4] for f in os.listdir("profiles") if f.endswith(".npz")) if os.path.isdir("profiles") else []
    if not names:
        print("Train a profile first.")
        return
    m = np.load(f"profiles/{names[pick('Which machine and bit?', names)]}.npz")
    for path in choose_files("Which recordings do you want to check?"):
        holes, X = hole_table(path, float(m["rpm"]))
        lines, missing = judge(holes, X, m["mu"], m["sd"], float(m["limit"]),
                               len(np.load(path)["accel"]))
        print(f"\n{path}: {len(holes)} holes, threshold {float(m['limit']):.1f}")
        for n, when, d, state, why in lines:
            print(f"  hole {n:3d} at {when:6.1f} s  D={d:6.1f}  {state:5s}  {why}")
        if missing is not None:
            print(f"  ALERT: expected a hole near {missing:.1f} s but felt none. Check for breakage.")

# ---------- ESP32-C3: export a profile, and listen for its results ----------
def export_menu():
    names = sorted(f[:-4] for f in os.listdir("profiles") if f.endswith(".npz")) if os.path.isdir("profiles") else []
    if not names:
        print("Train a profile first.")
        return
    name = names[pick("Which profile?", names)]
    m = np.load(f"profiles/{name}.npz")
    mu, sd, rpm = m["mu"], m["sd"], float(m["rpm"])
    size = name.split("_")[-1]
    holes = []                                    # one healthy and one chipped test hole
    for kind, number in (("healthy_test", 4), ("chipped", 20)):
        path = f"data/sim_{size}_{kind}.npz"
        if os.path.exists(path):
            accel = np.load(path)["accel"]
            a, b = find_holes(accel)[number]
            raw = np.round(accel[a:b] * 4096).astype(int)
            d = np.abs((features(raw / 4096, rpm) - mu) / sd).max()
            holes.append((kind, raw, d))
    if not holes:
        print(f"No simulated files for size {size}. Make simulated data first.")
        return
    join = lambda v: ",".join(f"{x:.8g}" for x in v)
    lines = ["// Made by drill.py. Do not edit.", "#pragma once",
             f"const float PROFILE_RPM = {rpm};", f"const float PROFILE_LIMIT = {float(m['limit']):.6f};",
             f"const float PROFILE_MU[] = {{{join(mu)}}};", f"const float PROFILE_SD[] = {{{join(sd)}}};",
             f"const int N_TEST = {len(holes)};"]
    for i, (kind, raw, d) in enumerate(holes):
        lines.append(f"const int16_t HOLE{i}[] = {{{','.join(map(str, raw.ravel()))}}};")
    lines += [f"const int16_t *TEST_DATA[] = {{{','.join(f'HOLE{i}' for i in range(len(holes)))}}};",
              f"const int TEST_LEN[] = {{{','.join(str(len(h[1])) for h in holes)}}};",
              f"const float TEST_D[] = {{{join([h[2] for h in holes])}}};",
              "const char *TEST_NAME[] = {" + ",".join(f'"{h[0]}"' for h in holes) + "};"]
    os.makedirs("c3_test", exist_ok=True)
    with open("c3_test/profile.h", "w") as f:
        f.write("\n".join(lines) + "\n")
    print("Wrote c3_test/profile.h")

def listen_menu():
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("", 5005))
        s.settimeout(1.0)
        print("Listening for the ESP32. Press Ctrl+C to stop.")
        try:
            while True:
                try:
                    data, addr = s.recvfrom(1024)
                    print(time.strftime("%H:%M:%S"), data.decode(errors="replace"))
                except socket.timeout:
                    pass
        except KeyboardInterrupt:
            print()

# ---------- Live monitor: ESP32 sends raw data, the laptop does everything ----------
MIN_EVENT = 0.08      # g. Anything weaker than this is not an event. Lower it if real holes are missed.

class Live:
    """Feed it acceleration samples (in g). It learns normal, then scores each event."""
    def __init__(self, rpm=0.0, learn=20, say=print):
        self.rpm, self.learn, self.say = rpm, learn, say
        self.pending = np.zeros((0, 3))
        self.quiet, self.hole, self.table, self.flags = [], [], [], []
        self.high = self.low = self.model = None
        self.number = 0

    def add(self, samples):
        self.pending = np.vstack([self.pending, samples])
        while len(self.pending) >= 20:                      # 20 ms windows
            self.window(self.pending[:20])
            self.pending = self.pending[20:]

    def window(self, w):
        r = np.sqrt(((w - w.mean(0)) ** 2).sum(1).mean())
        if self.high is None:                               # first 3 s: idle level
            self.quiet.append(r)
            if len(self.quiet) == 150:
                m0 = np.median(self.quiet)
                s0 = 1.4826 * np.median(np.abs(np.array(self.quiet) - m0))
                self.high = max(m0 + 5 * s0, 3 * m0, MIN_EVENT)    # ignore small bumps
                self.low = max(m0 + 2 * s0, 1.5 * m0, MIN_EVENT / 2)
                self.say(f"idle {m0:.4f} g. Event starts above {self.high:.4f} g")
                self.say(f"Now make {self.learn} NORMAL events, about 1 second apart.")
            return
        if self.hole:
            if r >= self.low and len(self.hole) < 51:       # up to about 1 s
                self.hole.append(w)
                return
            if len(self.hole) >= 3:                         # ignore bumps under 60 ms
                self.event(np.vstack(self.hole))
            self.hole = []
        elif r > self.high:
            self.hole = [w]

    def event(self, seg):
        f = features(seg, self.rpm)
        strength = f"strength {f[0]:.3f} g"
        if self.model is None:
            self.table.append(f)
            self.say(f"learned {len(self.table)} of {self.learn}   {strength}")
            if len(self.table) == self.learn:
                self.model = fit([np.array(self.table)])
                self.say(f"LEARNING DONE. Threshold {self.model[2]:.1f}. Monitoring now.")
            return
        mu, sd, limit = self.model
        z = (f - mu) / sd
        worst = int(np.abs(z).argmax())
        d = abs(z[worst])
        self.flags.append(d > limit)
        self.number += 1
        state = "ALERT" if d > 3 * limit or sum(self.flags[-3:]) >= 2 else "watch" if d > limit else "ok"
        self.say(f"event {self.number}  {strength}  D={d:.1f}  {state}  ({NAMES[worst]} z={z[worst]:+.1f})")

def usb_bytes(port):
    """Yield raw bytes from the board over USB."""
    import serial
    with serial.Serial(port, 921600, timeout=0.05) as link:
        time.sleep(2)                                       # opening the port restarts the board
        link.reset_input_buffer()
        while True:
            yield link.read(512)

def wifi_bytes(port=5005):
    """Yield raw bytes from the board's UDP packets."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("", port))
        sock.settimeout(0.05)
        while True:
            try:
                yield sock.recv(2048)
            except socket.timeout:
                yield b""

def follow(source, monitor):
    buf, heard = bytearray(), time.time()
    for chunk in source:
        buf += chunk
        raw = b"".join(p for t, _, p in parse(buf) if t == "V")
        if raw:
            heard = time.time()
            monitor.add(np.frombuffer(raw, ">i2").reshape(-1, 3) / 4096)
        elif time.time() - heard > 3:
            print("No data from the board.")
            heard = time.time()

def live_menu():
    if pick("How is the board connected?", ["Wi-Fi", "USB"]) == 0:
        source = wifi_bytes()
    else:
        from serial.tools import list_ports
        ports = list(list_ports.comports())
        if not ports:
            print("No board found.")
            return
        source = usb_bytes(ports[pick("Which one is your board?", [p.description for p in ports])].device)
    print("Keep the sensor STILL for 3 seconds after data starts. Press Ctrl+C to stop.")
    try:
        follow(source, Live())
    except KeyboardInterrupt:
        print()
    except Exception as e:
        print("Could not read the board:", e)

def main():
    while True:
        i = pick("What do you want to do?",
                 ["Record sensors", "Prepare bit images", "Make simulated data",
                  "Look at a recording", "Train vibration model", "Check recordings",
                  "Export profile to ESP32", "Listen to ESP32", "Live monitor", "Quit"])
        if i == 9:
            return
        (record_menu, prepare_images, make_practice_data, look_menu,
         train_menu, check_menu, export_menu, listen_menu, live_menu)[i]()

if __name__ == "__main__":
    main()
