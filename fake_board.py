#!/usr/bin/env python3
"""fake_board.py - SIMULATED board for testing drill_model.py without hardware.

*** EVERYTHING THIS PROGRAM SENDS IS SIMULATED. It is not a real drill. ***
It sends the same packets as drill_all_c3.ino (vibration, current, sound, temperature)
to this laptop, following a scripted story:

   0 - 5 s     motor OFF (the model learns zero and the quiet levels)
   5 s         motor ON, idle (the model learns the idle levels)
   cycles 1-8  a new bit (the model learns the baseline)
   cycles 9-24 the bit slowly wears: more load, more vibration, more sound, then squealing
   cycle 12    one vibration spike seen by the vibration sensor ONLY (must NOT be called a break)
   cycle 26    the bit breaks: vibration spike + sound crack + current overload, cycle ends early

Run the model in one terminal and this in another:
   python drill_model.py
   python fake_board.py            (about 70 seconds)
"""
import argparse
import math
import random
import socket
import struct
import time

CYCLE_PERIOD = 1.8        # seconds from one hole to the next
CUT_TIME = 1.0            # seconds of cutting per hole
FIRST_CYCLE = 12.5        # seconds after start
BREAK_CYCLE = 26
BREAK_MODE = "full"       # full = jam + vibration + sound crack; early = vibration spike and an early end only
SPIKE_CYCLE = 12
MOTOR_ON = 5.0
IDLE_A = 0.5


WEAR_ON = True


def wear(k):
    return 0.0 if (k <= 8 or not WEAR_ON) else min(0.07 * (k - 8), 1.0)


def cycle_of(t):
    """Return (cycle number, seconds since its start) if t is inside a cut, else (None, None)."""
    if t < FIRST_CYCLE:
        return None, None
    k = int((t - FIRST_CYCLE) // CYCLE_PERIOD) + 1
    dt = (t - FIRST_CYCLE) - (k - 1) * CYCLE_PERIOD
    length = 0.65 if k == BREAK_CYCLE else CUT_TIME
    return (k, dt) if dt < length else (None, None)


def amps_at(t):
    if t < MOTOR_ON:
        return 0.0
    k, dt = cycle_of(t)
    a = IDLE_A + random.gauss(0, 0.01)
    if k is not None:
        w = wear(k)
        ramp = min(dt / 0.15, 1.0)
        a += 1.0 * (1 + 0.8 * w) * ramp + random.gauss(0, 0.03)
        if k == BREAK_CYCLE and BREAK_MODE == "full" and 0.5 <= dt < 0.6:
            a += 3.5                                   # overload as the bit jams and snaps
    return a


def vib_at(t):
    """Vibration in g along z (gravity is added by the caller)."""
    if t < MOTOR_ON:
        return random.gauss(0, 0.003)
    k, dt = cycle_of(t)
    v = random.gauss(0, 0.02) + 0.02 * math.sin(2 * math.pi * 100 * t)
    if k is not None:
        w = wear(k)
        lo = 0.18 * (1 + 1.0 * w)
        hi = 0.015 + 0.10 * w
        v = (random.gauss(0, 0.03 * (1 + w)) + lo * math.sin(2 * math.pi * 120 * t)
             + hi * math.sin(2 * math.pi * 330 * t + 1.0))
        if k == SPIKE_CYCLE and 0.5 <= dt < 0.65:
            v += 1.2 * math.sin(2 * math.pi * 200 * t) + random.gauss(0, 0.3)      # vibration-only spike
        if k == BREAK_CYCLE and 0.5 <= dt < 0.65:
            v += 1.5 * math.sin(2 * math.pi * 200 * t) + random.gauss(0, 0.4)
    return v


def sound_at(t):
    """(rms, peak, crossings per 50 ms) of the 50 ms window ending at t."""
    if t < MOTOR_ON:
        r = 8 + random.gauss(0, 0.8)
        return r, 2.5 * r, 5
    k, dt = cycle_of(t - 0.025)
    r, c = 12 + random.gauss(0, 0.6), 100
    if k is not None:
        w = wear(k)
        r = 22 * (1 + 0.8 * w) + random.gauss(0, 1.0)
        if w > 0.6 and 0.4 <= dt < 0.7:
            r, c = 30 + random.gauss(0, 1.5), 300      # squeal at 3000 Hz
        if k == BREAK_CYCLE and BREAK_MODE == "full" and 0.5 <= dt < 0.6:
            return 150, 900, 120                       # sudden crack
    return r, 3.0 * r, c


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5005)
    ap.add_argument("--seconds", type=float, default=72.0)
    ap.add_argument("--break-mode", choices=["full", "early"], default="full")
    ap.add_argument("--healthy", action="store_true", help="a bit that never wears or breaks")
    a = ap.parse_args()
    global BREAK_MODE, BREAK_CYCLE, SPIKE_CYCLE, WEAR_ON
    BREAK_MODE = a.break_mode
    if a.healthy:
        BREAK_CYCLE = SPIKE_CYCLE = 10 ** 6
        WEAR_ON = False
    print("*** SIMULATED DATA: this is not a real drill ***")
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dest = (a.host, a.port)
    start = time.time()
    step = 0.02
    n = 0
    next_m = 0.05
    next_t = 2.0
    while True:
        t_end = (n + 1) * step
        if t_end > a.seconds:
            break
        wait = start + t_end - time.time()
        if wait > 0:
            time.sleep(wait)
        ms = int(t_end * 1000)
        # vibration: 20 samples, 1 kHz
        body = b""
        for i in range(20):
            ts = n * step + i * 0.001
            v = vib_at(ts)
            x = int(4096 * 0.3 * v + random.gauss(0, 3))
            y = int(4096 * 0.3 * v + random.gauss(0, 3))
            z = int(4096 * (1.0 + v))
            body += struct.pack(">hhh", max(-32768, min(32767, x)), max(-32768, min(32767, y)),
                                max(-32768, min(32767, z)))
        sock.sendto(b"\xa5\x5aV" + struct.pack("<HI", len(body), ms) + body, dest)
        # current: pin millivolts (sensor 2.56 V at zero, divider 0.5)
        mv = int(1280 + amps_at(t_end) * 0.185 * 1000 * 0.5 + random.gauss(0, 2))
        sock.sendto(b"\xa5\x5aC" + struct.pack("<HIHh", 4, ms, mv, -1000), dest)
        # sound every 50 ms
        if t_end >= next_m:
            next_m += 0.05
            r, p, c = sound_at(t_end)
            sock.sendto(b"\xa5\x5aM" + struct.pack("<HIHHH", 6, ms, int(r), int(p), int(c)), dest)
        # temperature every 2 s (whole degrees, like a DHT11)
        if t_end >= next_t:
            next_t += 2.0
            k = max(0, int((t_end - FIRST_CYCLE) // CYCLE_PERIOD) + 1)
            temp = round(27 + 0.05 * k) * 10
            sock.sendto(b"\xa5\x5aT" + struct.pack("<HIh", 2, ms, temp), dest)
        n += 1
    print("Simulation finished.")


if __name__ == "__main__":
    main()
