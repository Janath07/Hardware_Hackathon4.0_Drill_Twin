# Detect drill bit DAMAGE and BREAKAGE from vibration. Keep this next to drill.py.
#   python detect.py        use the saved baseline, or learn one if there is none
#   python detect.py new    forget the baseline and learn again (new bit, or sensor moved)
#   python detect.py show   only show current and temperature (to check the wiring)
# Vibration decides. Current and temperature only cross-check it (no ML).
import csv, os, struct, sys, time
import numpy as np
from drill import NAMES, Live, features, fit, parse, wifi_bytes

LEARN = 30                      # healthy holes to learn from
BASELINE = "baseline.npz"       # what "healthy" looks like
LOG = "drill_log.csv"           # one line for every checked hole
ACS_MV_PER_A = 185              # 5 A module: 185, 20 A module: 100, 30 A module: 66
DIVIDER = 1.5                   # undoes the 10k / 20k resistors


class Detector(Live):
    def __init__(self, gravity, say=print, fresh=False):
        super().__init__(learn=LEARN, say=say)
        self.gravity = np.asarray(gravity)      # tells us which way the sensor is facing
        self.count = 0                          # samples processed so far (our clock)
        self.starts = []                        # when each hole began
        self.missing_told = False
        self.weak = 0                           # very weak holes in a row
        self.amps = []                          # (time, amps) recent current readings
        self.idle_amps = []                     # current while not drilling
        self.rises = []                         # extra current in each learning hole
        self.rise = None                        # normal extra current while drilling
        self.temp = self.first_temp = None
        if not fresh and os.path.exists(BASELINE):
            self.load()

    def load(self):
        b = np.load(BASELINE)
        cos = self.gravity @ b["gravity"] / np.linalg.norm(self.gravity) / np.linalg.norm(b["gravity"])
        if np.degrees(np.arccos(np.clip(cos, -1, 1))) > 10:
            self.say("The sensor has turned since the baseline was saved, so I will learn again.")
            return
        self.model = (b["mu"], b["sd"], float(b["limit"]))
        self.normal, self.usual = float(b["normal"]), float(b["usual"])
        if "rise" in b.files and np.isfinite(b["rise"]):
            self.rise = float(b["rise"])
        self.say("Saved baseline loaded. No learning needed.")

    def side(self, mv, temp):
        amps = mv * DIVIDER / ACS_MV_PER_A       # only changes matter, so no zero point needed
        now = self.count + len(self.pending)
        self.amps = self.amps[-200:] + [(now, amps)]
        if not self.hole:
            self.idle_amps = self.idle_amps[-100:] + [amps]
        if temp is not None:
            self.temp = temp
            if self.first_temp is None:
                self.first_temp = temp

    def extra_current(self, start):
        inside = [a for t, a in self.amps if t > start]
        if not inside or not self.idle_amps:
            return None
        return float(np.mean(inside) - np.median(self.idle_amps))

    def cross_check(self, rise, bad):
        if rise is None or self.rise is None:
            return "current: no data", None
        if abs(self.rise) < 0.03:
            return "current: change too small to judge", None
        ratio = rise / self.rise
        unusual = ratio > 1.3 or ratio < 0.5
        if bad:
            text = "CONFIRMED by current" if unusual else "current normal, so not confirmed"
        else:
            text = "current unusual, watch" if unusual else "current ok"
        return f"{text} ({ratio:.1f} x)", ratio

    def window(self, w):
        super().window(w)
        self.count += len(w)
        # BREAKAGE: holes stop appearing
        if self.model is not None and self.starts and not self.hole and not self.missing_told:
            if self.count - self.starts[-1] > 2.5 * self.usual:
                self.say("NO HOLE SEEN for a long time. Bit broken, or machine paused? CHECK THE BIT.")
                self.missing_told = True

    def event(self, seg):
        self.starts.append(self.count - len(seg))
        self.missing_told = False
        f = features(seg, self.rpm)
        rise = self.extra_current(self.starts[-1])
        if self.model is None:
            self.table.append(f)
            if rise is not None:
                self.rises.append(rise)
            self.say(f"learning hole {len(self.table)} of {self.learn}   strength {f[0]:.3f} g")
            if len(self.table) == self.learn:
                self.finish_learning()
            return
        mu, sd, limit = self.model
        z = (f - mu) / sd
        worst = int(np.abs(z).argmax())
        d = abs(z[worst])
        self.number += 1
        ratio = f[0] / self.normal
        self.weak = self.weak + 1 if ratio < 0.4 else 0
        if ratio > 3:                                   # one huge jolt is enough
            state = "POSSIBLE BREAK - STOP AND CHECK"
        elif self.weak >= 2:                            # two weak holes in a row
            state = "POSSIBLE BREAK - STOP AND CHECK"
        elif self.weak == 1:                            # could be a small bump: wait
            state = "watch (very weak)"
        else:
            self.flags.append(d > limit)
            if d > 3 * limit or sum(self.flags[-3:]) >= 2:
                state = "DAMAGE - CHECK THE BIT"
            else:
                state = "watch" if d > limit else "ok"
        check, current_ratio = self.cross_check(rise, state.startswith(("DAMAGE", "POSSIBLE")))
        heat = ""
        if self.temp is not None:
            hot = self.temp - self.first_temp >= 5
            heat = f"   {self.temp:.0f} C" + (" TEMPERATURE RISING" if hot else "")
        self.say(f"hole {self.number}   strength {f[0]:.3f} g ({ratio:.1f} x normal)   "
                 f"D={d:.1f} of {limit:.1f}   {state}   [{NAMES[worst]}]   {check}{heat}")
        self.log([time.strftime("%Y-%m-%d %H:%M:%S"), self.number, round(float(f[0]), 4),
                  round(float(ratio), 2), round(float(d), 2), round(float(limit), 2), state, NAMES[worst],
                  "" if current_ratio is None else round(current_ratio, 2), self.temp, check])

    def finish_learning(self):
        self.model = fit([np.array(self.table)])
        self.normal = float(np.median([row[0] for row in self.table]))
        self.usual = float(np.median(np.diff(self.starts)))
        self.rise = float(np.median(self.rises)) if self.rises else None
        mu, sd, limit = self.model
        np.savez(BASELINE, mu=mu, sd=sd, limit=limit, normal=self.normal,
                 usual=self.usual, gravity=self.gravity,
                 rise=np.nan if self.rise is None else self.rise)
        self.say("LEARNING DONE and saved. Monitoring now.")

    def log(self, row):
        new = not os.path.exists(LOG)
        try:
            with open(LOG, "a", newline="") as file:
                out = csv.writer(file)
                if new:
                    out.writerow(["time", "hole", "strength_g", "times_normal", "D", "limit",
                                  "result", "most_unusual", "current_times_normal",
                                  "temp_C", "cross_check"])
                out.writerow(row)
        except PermissionError:
            self.say("(could not write the log: close holes_log.csv in Excel)")


def side_values(frames):
    for kind, _, payload in frames:
        if kind == "C" and len(payload) == 4:
            mv, tenths = struct.unpack("<Hh", payload)
            yield mv, None if tenths == -1000 else tenths / 10


def show():
    buf, last = bytearray(), time.time()
    got = []
    for chunk in wifi_bytes():
        buf += chunk
        got += list(side_values(parse(buf)))
        if time.time() - last >= 1:
            if got:
                mv = np.mean([g[0] for g in got])
                temp = got[-1][1]
                print(f"current sensor output {mv * DIVIDER:5.0f} mV   "
                      f"temperature {'no reading' if temp is None else f'{temp:.1f} C'}")
            else:
                print("No current/temperature data. Is step2.ino on the board?")
            got, last = [], time.time()


def main():
    if "show" in sys.argv[1:]:
        return show()
    fresh = "new" in sys.argv[1:]
    print("Turn the spindle ON, do not drill, keep still for 3 seconds. Ctrl+C to stop.")
    buf, early, start, monitor = bytearray(), [], None, None
    heard = time.time()
    for chunk in wifi_bytes():
        buf += chunk
        frames = parse(buf)
        if monitor:
            for mv, temp in side_values(frames):
                monitor.side(mv, temp)
        raw = b"".join(p for t, _, p in frames if t == "V")
        if not raw:
            if time.time() - heard > 3:
                print("No data from the board.")
                heard = time.time()
            continue
        heard = time.time()
        samples = np.frombuffer(raw, ">i2").reshape(-1, 3) / 4096
        if monitor:                                  # sensor already checked
            monitor.add(samples)
            continue
        start = start or heard
        early.append(samples)
        if heard - start < 3:
            continue
        data = np.vstack(early)
        rate = len(data) / (heard - start)
        gravity = data.mean(0)
        print(f"sensor check: {rate:.0f} samples/s, gravity {np.linalg.norm(gravity):.2f} g")
        if not (850 < rate < 1150 and 0.8 < np.linalg.norm(gravity) < 1.2):
            print("STOP: need about 1000 samples/s and 1 g. Fix the sensor data first.")
            return
        monitor = Detector(gravity, fresh=fresh)
        monitor.add(data)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print()
