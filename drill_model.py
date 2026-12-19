#!/usr/bin/env python3
"""drill_model.py - multisensor drill bit condition monitor (runs on the laptop).

Listens on UDP port 5005 for the packets of drill_all_c3.ino (vibration 'V', current 'C',
sound 'M', temperature 'T') and tells you what is happening to the DRILL BIT:

    LEARNING   the monitor is learning the machine or the new bit
    HEALTHY    the bit cuts like it did when it was new
    WEAR       the bit has started to wear (cutting load, vibration, sound drifted up)
    WORN       replace the bit soon
    BROKEN     a break was confirmed by at least TWO different sensors (latched)

It is about the bit only, not the hole size or hole quality.

Run:   python drill_model.py            (needs numpy)
Keys (type then Enter):  n = new bit (learn the baseline again)   r = relearn everything   q = quit

How it works (details in the comments below):
  1. Learn the zero of the current sensor and the quiet levels (motor OFF), then the idle levels
     (motor ON, not drilling).
  2. Cut the stream into drilling cycles (holes) using the motor current.
  3. For every cycle compute: cutting load (A), vibration level (g) and its high-frequency
     share, sound level, squeal (chirp) share, temperature rise.
  4. The first BASELINE_CYCLES cycles are taken as the new bit. Every later cycle is compared
     with them using robust z-scores (median and MAD), so it adapts to any bit and machine.
  5. A fused wear score with a smoothing trend and a rule that two sensors must agree.
  6. Breakage: needs a current event (overload or early end of the cycle) AND a vibration or
     sound spike together. A spike seen by one sensor alone is logged but never called BROKEN.

All thresholds are engineering assumptions until they are checked on real bits (see CONFIG).
"""
import argparse
import csv
import math
import os
import socket
import struct
import sys
import threading
import time
from collections import deque

import numpy as np

# ============================================================================ CONFIG
PORT = 5005
COUNTS_PER_G = 4096.0            # MPU6050 at +/-8 g
VIB_RATE = 1000.0                # vibration samples per second
DIVIDER_RATIO = 0.5              # 10k / 10k divider in front of the ESP32 pin
SENSITIVITY = 0.185              # ACS712 volts per amp (0.185 for the 5 A version, 0.100 for 20 A, 0.066 for 30 A)
DEADBAND_A = 0.03                # currents smaller than this count as zero
SHOW_MAGNITUDE = True            # use |current| (a motor reversing for a moment is not a negative load)

TICK = 0.1                       # analysis step in seconds
ZERO_S, WAIT_S, IDLE_S = 3.0, 5.0, 3.0   # learning: motor OFF, time to switch ON, motor idle

# drilling cycle detection (from the motor current)
LIMIT_TIMES, MIN_RISE_A, RELEASE = 1.5, 0.15, 0.8
ENTER_TICKS, EXIT_TICKS = 2, 2   # 0.2 s above the limit starts a cycle, 0.2 s below ends it
MIN_CYCLE_S = 0.4                # shorter than this is a blip, not a hole

# baseline
BASELINE_CYCLES = 8              # the first cycles of a new bit
REL_FLOOR = 0.05                 # a scale is never smaller than 5 % of the baseline value
ABS_FLOOR = {"cur": 0.05, "vib": 0.05, "hf": 0.02, "snd": 0.05}

# wear score
WEIGHTS = {"cur": 0.35, "vib": 0.40, "snd": 0.25}
CHIRP_FULL = 0.10                # a chirp share of 10 % of the cycle counts as z = 1
EWMA_ALPHA = 0.3
WEAR_AT, WORN_AT = 1.5, 3.0      # smoothed wear score (0 = like new, 6 = maximum)
AGREE_Z = 2.0                    # a sensor "agrees" when its z-score is above this
UP_CYCLES = {1: 3, 2: 2}         # cycles in a row needed to enter WEAR / WORN
DOWN_CYCLES = 4
TEMP_RISE_C = 10.0               # temperature rise (C) that counts as one more agreeing sign

# breakage
JAM_TIMES = 3.0                  # overload: current above idle + this x the normal cutting load
VIB_SPIKE_TIMES = 3.0            # vibration above this x its running level in the cycle
SND_PEAK_TIMES, SND_RMS_TIMES = 4.0, 2.5
CONFIRM_WINDOW_S = 0.6           # evidence of two sensors must fall within this time
EARLY_END = 0.75                 # a cycle shorter than this x the normal duration ended early
LOUD_TIMES = 1.6                 # sound is "loud" above this x the quiet level
CHIRP_HZ = 2000                  # a squeal is loud and above this pitch

LOG_DIR = "drill_logs"
# ===========================================================================


def read_frames(data):
    """Yield (type, millis, payload) for every complete frame in one UDP packet."""
    i = 0
    while i + 9 <= len(data):
        if data[i] != 0xA5 or data[i + 1] != 0x5A:
            i += 1
            continue
        kind = chr(data[i + 2])
        length = struct.unpack_from("<H", data, i + 3)[0]
        millis = struct.unpack_from("<I", data, i + 5)[0]
        if i + 9 + length > len(data):
            break
        yield kind, millis, data[i + 9:i + 9 + length]
        i += 9 + length


class Receiver(threading.Thread):
    """Collects the packets. Time stamps are the arrival time on the laptop (a few ms of jitter)."""

    def __init__(self, port):
        super().__init__(daemon=True)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
        self.sock.bind(("", port))
        self.sock.settimeout(0.5)
        self.lock = threading.Lock()
        self.vib, self.cur, self.snd, self.tmp = [], [], [], []
        self.last = {}                      # kind -> arrival time of the latest packet
        self.count = {}                     # kind -> packets since the last rate report

    def run(self):
        while True:
            try:
                data, _ = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            now = time.time()
            with self.lock:
                for kind, _ms, p in read_frames(data):
                    self.last[kind] = now
                    self.count[kind] = self.count.get(kind, 0) + 1
                    if kind == "V" and len(p) >= 6:
                        n = len(p) // 6
                        s = np.frombuffer(p[:n * 6], dtype=">i2").reshape(n, 3) / COUNTS_PER_G
                        self.vib.append(s)
                    elif kind == "C" and len(p) >= 2:
                        self.cur.append(struct.unpack_from("<H", p)[0])
                    elif kind == "M" and len(p) >= 6:
                        self.snd.append(struct.unpack_from("<HHH", p))
                    elif kind == "T" and len(p) >= 2:
                        self.tmp.append(struct.unpack_from("<h", p)[0] / 10.0)

    def take(self):
        with self.lock:
            out = (self.vib, self.cur, self.snd, self.tmp)
            self.vib, self.cur, self.snd, self.tmp = [], [], [], []
        return out

    def rates(self):
        with self.lock:
            c, self.count = self.count, {}
        return c


def vib_features(chunks):
    """rms (g), peak (g) and the share of energy in 250-500 Hz of one 0.1 s window."""
    if not chunks:
        return None
    s = np.concatenate(chunks)
    n = len(s)
    if n < 40:
        return None
    mag = np.sqrt((s ** 2).sum(axis=1))
    ac = mag - mag.mean()                            # gravity and orientation removed
    rms = float(np.sqrt(np.mean(ac ** 2)))
    peak = float(np.max(np.abs(ac)))
    spec = np.abs(np.fft.rfft(ac * np.hanning(n))) ** 2
    freq = np.fft.rfftfreq(n, d=1.0 / VIB_RATE)
    total = spec[(freq >= 10) & (freq <= 500)].sum()
    high = spec[(freq >= 250) & (freq <= 500)].sum()
    return rms, peak, (float(high / total) if total > 1e-12 else 0.0)


def mad_scale(values, key):
    med = float(np.median(values))
    mad = 1.4826 * float(np.median(np.abs(np.array(values) - med)))
    return med, max(mad, REL_FLOOR * abs(med), ABS_FLOOR[key])


class Log:
    def __init__(self, enabled):
        self.enabled = enabled
        if not enabled:
            return
        os.makedirs(LOG_DIR, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        self.cyc = open(os.path.join(LOG_DIR, f"cycles_{stamp}.csv"), "w", newline="")
        self.evt = open(os.path.join(LOG_DIR, f"events_{stamp}.csv"), "w", newline="")
        self.cw, self.ew = csv.writer(self.cyc), csv.writer(self.evt)
        self.cw.writerow(["time", "cycle", "duration_s", "load_A", "vib_ratio", "hf_share", "snd_ratio",
                          "chirp_share", "temp_rise_C", "z_cur", "z_vib", "z_snd", "wear", "wear_smooth", "state"])
        self.ew.writerow(["time", "event", "detail"])

    def cycle(self, row):
        if self.enabled:
            self.cw.writerow(row)
            self.cyc.flush()

    def event(self, kind, detail):
        if self.enabled:
            self.ew.writerow([time.strftime("%H:%M:%S"), kind, detail])
            self.evt.flush()


def say(text, bell=False):
    print(("\a" if bell else "") + text, flush=True)


class Model:
    def __init__(self, log):
        self.log = log
        self.reset_all()

    # ------------------------------------------------------------------ resets
    def reset_all(self):
        self.phase = "zero"
        self.phase_t0 = None
        self.zero_v, self.q_vib, self.q_snd = [], [], []
        self.i_amps, self.i_vib, self.i_snd, self.i_hf = [], [], [], []
        self.zero = self.idle = self.limit = None
        self.vib_idle = self.snd_idle = self.snd_quiet = self.vib_quiet = None
        self.has_vib = self.has_snd = False
        self.temp = self.temp0 = None
        self.live = {}
        self.reset_bit()

    def reset_bit(self):
        self.rows = []                    # feature rows of the cycles so far
        self.base = None
        self.state = "LEARNING"
        self.level = 0
        self.up_count = self.down_count = 0
        self.wear = self.wear_s = 0.0
        self.wear_hist = []
        self.in_cut = False
        self.enter_run = self.exit_run = 0
        self.pre = deque(maxlen=ENTER_TICKS)
        self.ticks = []
        self.evid = []                    # [time, kind, confirmed]
        self.cycle_no = 0
        self.broken = False
        self.broken_t = 0.0
        self.temp0 = self.temp

    # ------------------------------------------------------------------ one analysis step
    def step(self, now, volts, vib, snd, temp):
        """volts: mean sensor volts or None; vib: (rms, peak, hf) or None;
        snd: list of (rms, peak, crossings) or []; temp: latest C or None."""
        if temp is not None:
            self.temp = temp
            if self.temp0 is None:
                self.temp0 = temp
        snd_rms = float(np.mean([s[0] for s in snd])) if snd else None
        snd_peak = float(max(s[1] for s in snd)) if snd else None
        if snd_peak is not None:                      # loudest sound since the last status line (a clap is shorter than one tick)
            self.snd_hold = max(getattr(self, 'snd_hold', 0.0), snd_peak)
        if self.phase != "run":
            self.learn(now, volts, vib, snd_rms)
            return
        if volts is None:
            return
        amps = (volts - self.zero) / SENSITIVITY
        amps = 0.0 if abs(amps) < DEADBAND_A else amps
        amps = abs(amps) if SHOW_MAGNITUDE else amps
        chirp = False
        if snd:
            ref = max(self.snd_idle, LOUD_TIMES * self.snd_quiet)
            chirp = any(s[0] > LOUD_TIMES * self.snd_quiet and s[2] / 2.0 / 0.05 > CHIRP_HZ and s[0] > 1.2 * ref
                        for s in snd)
        tick = dict(t=now, amps=amps,
                    vib=vib[0] if vib else None, vpeak=vib[1] if vib else None, hf=vib[2] if vib else None,
                    snd=snd_rms, speak=snd_peak, chirp=chirp, temp=self.temp)
        self.live = tick
        self.segment(tick)

    # ------------------------------------------------------------------ learning phases
    def learn(self, now, volts, vib, snd_rms):
        if self.phase_t0 is None:
            self.phase_t0 = now
            if self.phase == "zero":
                say("Step 1 of 3: motor OFF and the room quiet. Measuring zero and quiet levels (3 s) ...")
            elif self.phase == "wait":
                say("Step 2 of 3: switch the motor ON now. Do not drill yet (5 s) ...")
            else:
                say("Step 3 of 3: motor running, not drilling. Learning the idle levels (3 s) ...")
        el = now - self.phase_t0
        if self.phase == "zero":
            if volts is not None:
                self.zero_v.append(volts)
            if vib:
                self.q_vib.append(vib[0])
            if snd_rms is not None:
                self.q_snd.append(snd_rms)
            if el >= ZERO_S:
                if len(self.zero_v) < 10:
                    say("No current data received. Check the board is on, Wi-Fi and LAPTOP_IP. Trying again ...")
                    self.phase_t0 = None
                    self.zero_v, self.q_vib, self.q_snd = [], [], []
                    return
                self.zero = float(np.median(self.zero_v))
                self.has_vib = len(self.q_vib) >= 10
                self.has_snd = len(self.q_snd) >= 5
                self.vib_quiet = float(np.median(self.q_vib)) if self.has_vib else None
                self.snd_quiet = max(5.0, float(np.mean(self.q_snd))) if self.has_snd else 5.0
                say(f"Zero point {self.zero:.3f} V. Sensors seen: current yes, vibration "
                    f"{'yes' if self.has_vib else 'NO'}, sound {'yes' if self.has_snd else 'NO'}.")
                self.phase, self.phase_t0 = "wait", None
        elif self.phase == "wait":
            if el >= WAIT_S:
                self.phase, self.phase_t0 = "idle", None
        else:
            if volts is not None:
                a = abs((volts - self.zero) / SENSITIVITY)
                self.i_amps.append(0.0 if a < DEADBAND_A else a)
            if vib:
                self.i_vib.append(vib[0])
                self.i_hf.append(vib[2])
            if snd_rms is not None:
                self.i_snd.append(snd_rms)
            if el >= IDLE_S:
                if len(self.i_amps) < 10:
                    say("No current data while idling. Trying step 3 again ...")
                    self.phase_t0 = None
                    self.i_amps, self.i_vib, self.i_snd, self.i_hf = [], [], [], []
                    return
                self.idle = float(np.median(self.i_amps))
                self.limit = max(LIMIT_TIMES * self.idle, self.idle + MIN_RISE_A)
                if self.has_vib and self.i_vib:
                    self.vib_idle = max(float(np.median(self.i_vib)), self.vib_quiet, 0.003)
                if self.has_snd and self.i_snd:
                    self.snd_idle = max(float(np.mean(self.i_snd)), self.snd_quiet)
                else:
                    self.snd_idle = self.snd_quiet
                self.phase = "run"
                self.reset_bit()
                say(f"Learned: idle {self.idle:.2f} A, cycle starts above {self.limit:.2f} A.")
                say(f"Start drilling. The first {BASELINE_CYCLES} cycles teach the monitor what a good bit looks like. "
                    "Use a NEW bit for them.")

    # ------------------------------------------------------------------ cycle segmentation
    def segment(self, tick):
        hi = tick["amps"] > self.limit
        lo = tick["amps"] < RELEASE * self.limit
        if not self.in_cut:
            self.pre.append(tick)
            self.enter_run = self.enter_run + 1 if hi else 0
            if self.enter_run >= ENTER_TICKS:
                self.in_cut = True
                self.ticks = list(self.pre)
                self.exit_run = 0
                self.cycle_t0 = self.ticks[0]["t"]
                self.cycle_no += 1
            else:
                self.age_evidence(tick["t"])
                return
        else:
            self.ticks.append(tick)
            self.exit_run = self.exit_run + 1 if lo else 0
        self.detect_events(tick)
        if self.in_cut and self.exit_run >= EXIT_TICKS:
            self.end_cycle(tick["t"])

    # ------------------------------------------------------------------ breakage evidence
    def add_evidence(self, t, kind, detail):
        if any(e[1] == kind and t - e[0] < 0.3 for e in self.evid):
            return                                  # the same spike seen again in the next step
        part_of_break = self.broken and t - self.broken_t < 2.0      # the same break, seen a moment later
        self.evid.append([t, kind, part_of_break])
        self.log.event(kind, detail)

    def detect_events(self, tick):
        t = tick["t"]
        past = self.ticks[:-1]
        # overload: current far above the normal cutting load (needs the baseline, so not in the first cycles)
        if self.base:
            if tick["amps"] > self.idle + JAM_TIMES * max(self.base["cur"][0], 0.2):
                self.add_evidence(t, "jam", f"current {tick['amps']:.2f} A")
        # vibration spike against the normal cutting level (from the baseline, and from this cycle so far)
        pv = [p["vib"] for p in past if p["vib"] is not None]
        ref = None
        if self.base and "vib" in self.base:
            ref = self.base["vib"][0] * self.vib_idle
            if len(pv) >= 3:
                ref = max(ref, float(np.median(pv)))
        elif len(pv) >= 4:
            ref = float(np.median(pv))
        if tick["vib"] is not None and ref is not None and tick["vib"] > VIB_SPIKE_TIMES * ref:
            self.add_evidence(t, "vib", f"vibration {tick['vib']:.2f} g vs {ref:.2f} g")
        # sound crack against the normal cutting sound
        ps = [p["snd"] for p in past if p["snd"] is not None]
        floor = LOUD_TIMES * self.snd_quiet
        ref = None
        if self.base and "snd" in self.base:
            ref = max(self.base["snd"][0] * self.snd_idle, floor)
            if len(ps) >= 3:
                ref = max(ref, float(np.mean(ps)))
        elif len(ps) >= 4:
            ref = max(float(np.mean(ps)), floor)
        if tick["snd"] is not None and ref is not None:
            if tick["snd"] > SND_RMS_TIMES * ref and tick["speak"] > SND_PEAK_TIMES * ref:
                self.add_evidence(t, "snd", f"sound {tick['snd']:.0f} vs {ref:.0f}")
        self.confirm(t)

    def confirm(self, t, early_end=False):
        """BROKEN needs a current event and a vibration/sound spike close together in time."""
        recent = [e for e in self.evid if t - e[0] <= CONFIRM_WINDOW_S]
        kinds = {e[1] for e in recent}
        cur_ev = "jam" in kinds or early_end
        spike = kinds & {"vib", "snd"}
        if cur_ev and spike and not self.broken:
            what = ("current overload" if "jam" in kinds else "cycle ended early") + " + " + \
                   " + ".join({"vib": "vibration spike", "snd": "sound crack"}[k] for k in sorted(spike))
            for e in recent:
                e[2] = True
            self.broken = True
            self.broken_t = t
            self.state = "BROKEN"
            self.log.event("BROKEN", what)
            say(f"\n*** ALERT: DRILL BIT BROKEN in cycle {self.cycle_no} ({what}). STOP THE MACHINE. ***\n", bell=True)
        elif not early_end and {"vib", "snd"} <= kinds and not self.broken:
            if not any(e[1] == "impact" for e in self.evid[-6:]):
                self.evid.append([t, "impact", True])
                say(f"WARNING: vibration AND sound spike together in cycle {self.cycle_no}, current normal. "
                    "Check the bit.", bell=True)
                self.log.event("impact", "vibration and sound together, current normal")

    def age_evidence(self, t):
        for e in self.evid:
            if t - e[0] > CONFIRM_WINDOW_S + 0.2 and not e[2] and e[1] != "impact":
                e[2] = True
                names = {"jam": "current overload", "vib": "vibration spike", "snd": "sound spike"}
                say(f"  note: {names[e[1]]} seen by one sensor only, not confirmed (no break called)")
                self.log.event("unconfirmed", names[e[1]])
        self.evid = [e for e in self.evid if t - e[0] < 5.0]

    # ------------------------------------------------------------------ end of a cycle
    def end_cycle(self, t):
        ticks = self.ticks[:-EXIT_TICKS] if len(self.ticks) > EXIT_TICKS else self.ticks
        self.in_cut = False
        self.enter_run = 0
        self.pre.clear()
        dur = len(ticks) * TICK
        end_t = ticks[-1]["t"] if ticks else t
        early = bool(self.base) and dur < EARLY_END * self.base["dur"][0]
        if early:
            self.confirm(end_t, early_end=True)
        self.age_evidence(t)
        if dur < MIN_CYCLE_S:
            self.cycle_no -= 1
            return
        use = ticks[1:-1] if len(ticks) >= 6 else ticks

        def mean(key):                                  # median: one short spike must not move the cycle value
            v = [x[key] for x in use if x[key] is not None]
            return float(np.median(v)) if v else None

        f = {"dur": dur, "cur": mean("amps") - self.idle}
        if self.has_vib and mean("vib") is not None:
            f["vib"] = mean("vib") / self.vib_idle
            f["hf"] = mean("hf")
        if self.has_snd and mean("snd") is not None:
            f["snd"] = mean("snd") / self.snd_idle
            f["chirp"] = float(np.mean([1.0 if x["chirp"] else 0.0 for x in use]))
        f["temp"] = (self.temp - self.temp0) if self.temp is not None and self.temp0 is not None else None
        self.rows.append(f)
        self.cycle_no = len(self.rows)

        if self.base is None:
            if len(self.rows) >= BASELINE_CYCLES:
                self.make_baseline()
            else:
                say(f"cycle {self.cycle_no:3d}  {dur:4.1f} s  load +{f['cur']:.2f} A   learning the new bit "
                    f"({len(self.rows)}/{BASELINE_CYCLES})")
            return
        self.score(f, dur)

    def make_baseline(self):
        base = {"dur": (float(np.median([r["dur"] for r in self.rows])), 0)}
        for key in ("cur", "vib", "hf", "snd"):
            vals = [r[key] for r in self.rows if key in r and r[key] is not None]
            if len(vals) >= 3:
                base[key] = mad_scale(vals, key)
        self.base = base
        self.state = "HEALTHY"
        parts = [f"load +{base['cur'][0]:.2f} A"]
        if "vib" in base:
            parts.append(f"vibration x{base['vib'][0]:.1f} idle")
        if "snd" in base:
            parts.append(f"sound x{base['snd'][0]:.1f} idle")
        say(f"cycle {len(self.rows):3d}  baseline learned: " + ", ".join(parts) +
            f", {base['dur'][0]:.1f} s per cycle.  Now monitoring the bit.")
        self.log.event("baseline", ", ".join(parts))

    # ------------------------------------------------------------------ wear score
    def score(self, f, dur):
        def z(key):
            if key not in self.base or f.get(key) is None:
                return None
            med, scale = self.base[key]
            return float(min(max((f[key] - med) / scale, 0.0), 6.0))

        zc, zv_, zh, zs_ = z("cur"), z("vib"), z("hf"), z("snd")
        zv = None
        if zv_ is not None or zh is not None:
            parts = [(0.6, zv_), (0.4, zh)]
            parts = [(w, v) for w, v in parts if v is not None]
            zv = sum(w * v for w, v in parts) / sum(w for w, _ in parts)
        zs = zs_
        if f.get("chirp") is not None:
            zch = min(f["chirp"] / CHIRP_FULL, 6.0)
            zs = zch if zs is None else max(zs, zch)
        used = {k: v for k, v in (("cur", zc), ("vib", zv), ("snd", zs)) if v is not None}
        wsum = sum(WEIGHTS[k] for k in used)
        wear = sum(WEIGHTS[k] * v for k, v in used.items()) / wsum if wsum else 0.0
        agree = sum(1 for v in used.values() if v > AGREE_Z)
        if f.get("temp") is not None and f["temp"] >= TEMP_RISE_C and agree >= 1:
            agree += 1
        self.wear = wear
        self.wear_s = wear if not self.wear_hist else EWMA_ALPHA * wear + (1 - EWMA_ALPHA) * self.wear_s
        self.wear_hist.append(self.wear_s)

        target = 2 if (self.wear_s > WORN_AT and agree >= 2) else (1 if (self.wear_s > WEAR_AT and agree >= 2) else 0)
        old = self.level
        if target > self.level:
            self.up_count += 1
            self.down_count = 0
            if self.up_count >= UP_CYCLES[self.level + 1]:
                self.level += 1
                self.up_count = 0
        elif target < self.level:
            self.down_count += 1
            self.up_count = 0
            if self.down_count >= DOWN_CYCLES:
                self.level -= 1
                self.down_count = 0
        else:
            self.up_count = self.down_count = 0
        if not self.broken:
            self.state = ["HEALTHY", "WEAR", "WORN"][self.level]
        if self.level != old and not self.broken:
            if self.level == 2:
                say(f"\n*** ALERT: bit is WORN (cycle {self.cycle_no}). Replace it soon. ***\n", bell=True)
            elif self.level == 1:
                say(f"\n*** NOTICE: bit WEAR has started (cycle {self.cycle_no}). ***\n", bell=True)
            else:
                say(f"Bit condition improved back to {self.state}.")
            self.log.event(self.state, f"wear {self.wear_s:.2f}")

        extra = ""
        est = self.life_estimate()
        if est is not None:
            extra = f"   about {est} cycles to WORN (rough)"
        say(f"cycle {self.cycle_no:3d}  {dur:4.1f} s  load +{f['cur']:.2f} A   "
            f"vib x{f.get('vib', float('nan')):.1f}   sound x{f.get('snd', float('nan')):.1f}   "
            f"chirp {100 * f.get('chirp', 0):.0f}%   wear {self.wear_s:.1f}/6   [{self.state}]{extra}")
        self.log.cycle([time.strftime("%H:%M:%S"), self.cycle_no, round(dur, 2), round(f["cur"], 3),
                        round(f.get("vib", float("nan")), 3), round(f.get("hf", float("nan")), 3),
                        round(f.get("snd", float("nan")), 3), round(f.get("chirp", 0.0), 3),
                        "" if f.get("temp") is None else round(f["temp"], 1),
                        "" if zc is None else round(zc, 2), "" if zv is None else round(zv, 2),
                        "" if zs is None else round(zs, 2), round(self.wear, 2), round(self.wear_s, 2), self.state])

    def life_estimate(self):
        h = self.wear_hist[-15:]
        if len(h) < 8:
            return None
        x = np.arange(len(h), dtype=float)
        slope = float(np.polyfit(x, h, 1)[0])
        if slope < 0.02 or self.wear_s >= WORN_AT:
            return None
        n = (WORN_AT - self.wear_s) / slope
        return int(round(n)) if 0 < n < 500 else None

    # ------------------------------------------------------------------ one-line live status
    def status_line(self):
        if self.phase != "run":
            return None
        t = self.live
        if not t:
            return None
        bits = [f"[{self.state}]"]
        bits.append("CUTTING" if self.in_cut else "idle   ")
        bits.append(f"current {t['amps']:.2f} A")
        if t.get("vib") is not None:
            bits.append(f"vib {t['vib']:.2f} g")
        if t.get("snd") is not None:
            hold = getattr(self, "snd_hold", 0.0)
            self.snd_hold = 0.0
            loud = hold > max(30.0, 6.0 * (self.snd_quiet or 5.0))
            bits.append(f"sound {t['snd']:.0f} (loudest {hold:.0f}){' <<< LOUD SOUND' if loud else ''}")
        if t.get("temp") is not None:
            bits.append(f"temp {t['temp']:.1f} C")
        bits.append(f"cycles {len(self.rows)}")
        return "  ".join(bits)


def keyboard(model_box):
    for line in sys.stdin:
        cmd = line.strip().lower()
        m = model_box[0]
        if cmd == "n":
            m.reset_bit()
            say("New bit: learning the baseline again. The first cycles must be a good, new bit.")
        elif cmd == "r":
            m.reset_all()
            say("Relearning everything from step 1.")
        elif cmd == "q":
            os._exit(0)


def main():
    ap = argparse.ArgumentParser(description="Multisensor drill bit condition monitor")
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--no-log", action="store_true", help="do not write the csv logs")
    ap.add_argument("--quiet", action="store_true", help="hide the once-a-second status line")
    args = ap.parse_args()

    rx = Receiver(args.port)
    rx.start()
    model = Model(Log(not args.no_log))
    threading.Thread(target=keyboard, args=([model],), daemon=True).start()
    say(f"Drill bit monitor. Waiting for the board on UDP port {args.port} ...   (n = new bit, r = relearn, q = quit)")

    next_tick = time.time() + TICK
    next_status = time.time() + 1.0
    silent_told = set()
    while True:
        time.sleep(max(0.0, next_tick - time.time()))
        now = time.time()
        next_tick += TICK
        if next_tick < now:
            next_tick = now + TICK
        vib_c, cur_c, snd_c, tmp_c = rx.take()
        volts = None
        if cur_c:
            volts = float(np.mean(cur_c)) / 1000.0 / DIVIDER_RATIO
        model.step(now, volts, vib_features(vib_c), snd_c, tmp_c[-1] if tmp_c else None)

        # warn once when a sensor that was working goes silent
        if model.phase == "run":
            for kind, name, needed in (("V", "vibration", model.has_vib), ("M", "sound", model.has_snd),
                                       ("C", "current", True)):
                late = now - rx.last.get(kind, now)
                if needed and late > 2.0 and kind not in silent_told:
                    say(f"WARNING: no {name} data for {late:.0f} s. Check the board and Wi-Fi.")
                    silent_told.add(kind)
                elif late < 1.0:
                    silent_told.discard(kind)
        if not args.quiet and now >= next_status:
            next_status = now + 1.0
            line = model.status_line()
            if line:
                say("  " + line)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
