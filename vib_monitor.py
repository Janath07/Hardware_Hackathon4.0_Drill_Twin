"""Vibration monitor: shows the vibration value and whether it is HIGH or LOW.

Needs only numpy.  Works with step1_c3.ino (or step1.ino) sending UDP to port 5005.

  python vib_monitor.py          learn the quiet level for 3 seconds, then show HIGH / LOW
  python vib_monitor.py 0.15     use a fixed limit of 0.15 g instead of learning one

At the start, keep the machine in its normal quiet state (spindle ON if you want that to
count as normal, but NOT drilling) and do not touch the sensor for 3 seconds.
Press Ctrl+C to stop.
"""
import socket
import struct
import sys
import time

import numpy as np

PORT = 5005                  # same port as the board sends to
WINDOW = 100                 # samples per reading (100 samples = 0.1 second)
CALIBRATE_SECONDS = 3.0      # how long the quiet level is learned
HIGH_TIMES = 3.0             # HIGH when the level is more than 3 x the quiet level
MIN_LIMIT_G = 0.02           # but never set the limit below this (sensor noise floor)
RELEASE = 0.7                # goes back to LOW only below 70 % of the limit (stops flicker)
BAR_FULL_G = 0.5             # the bar is full at this level (only for the picture)
SAMPLES_PER_PACKET_MS = 20   # one packet = 20 samples = 20 ms


def read_packets(data):
    """Take the vibration samples out of one UDP datagram.
    Returns a list of (millis, samples) where samples has shape (n, 3) in g."""
    found, i = [], 0
    while True:
        i = data.find(b"\xa5\x5a", i)
        if i < 0 or len(data) - i < 9:
            return found
        kind, length, millis = struct.unpack_from("<cHI", data, i + 2)
        if length > 1024 or len(data) - i < 9 + length:
            i += 2                                  # false start, look further
            continue
        if kind == b"V" and length % 6 == 0 and length > 0:
            raw = np.frombuffer(data, ">i2", count=length // 2, offset=i + 9)
            found.append((millis, raw.reshape(-1, 3) / 4096.0))     # 4096 counts per g at +/-8 g
        i += 9 + length


def window_level(w):
    """Vibration level of one window, in g.
    Gravity is removed by subtracting the window's own average."""
    moving = w - w.mean(axis=0)
    size = np.sqrt((moving ** 2).sum(axis=1))      # strength of each sample, any direction
    return float(np.sqrt((size ** 2).mean())), float(size.max())    # (RMS level, peak)


def bar(level):
    n = int(round(min(level / BAR_FULL_G, 1.0) * 20))
    return "[" + "#" * n + "-" * (20 - n) + "]"


def main():
    fixed = float(sys.argv[1]) if len(sys.argv) > 1 else None

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    sock.bind(("", PORT))
    sock.settimeout(0.5)

    print(f"Listening on UDP port {PORT}. Waiting for the board ...")
    buffer = np.zeros((0, 3))
    last_ms = None
    lost = 0                       # samples missing because packets did not arrive
    got = 0                        # samples received in the current second
    rate, rate_start = 0, time.time()
    quiet_levels, limit = [], fixed
    started = None
    state = "LOW"
    last_data = time.time()

    while True:
        try:
            data, _ = sock.recvfrom(2048)
        except socket.timeout:
            if time.time() - last_data > 3:
                print("\nNo data from the board. Check Wi-Fi, LAPTOP_IP in the sketch and the firewall.")
                last_data = time.time()
            continue
        last_data = time.time()

        for millis, samples in read_packets(data):
            if last_ms is not None and millis != 0:
                gap = (millis - last_ms) & 0xFFFFFFFF
                if gap > 2 * SAMPLES_PER_PACKET_MS and gap < 5000:      # packets went missing
                    lost += int(gap / SAMPLES_PER_PACKET_MS) - 1
                    buffer = np.zeros((0, 3))                           # do not join across a gap
            last_ms = millis
            buffer = np.vstack([buffer, samples])
            got += len(samples)

            while len(buffer) >= WINDOW:
                w, buffer = buffer[:WINDOW], buffer[WINDOW:]
                level, peak = window_level(w)

                if limit is None:                                       # still learning the quiet level
                    started = started or time.time()
                    quiet_levels.append(level)
                    left = CALIBRATE_SECONDS - (time.time() - started)
                    print(f"\rLearning the quiet level ... {max(left, 0):.1f} s   now {level:.4f} g      ", end="")
                    if left <= 0:
                        quiet = float(np.median(quiet_levels))
                        limit = max(HIGH_TIMES * quiet, MIN_LIMIT_G)
                        gravity = float(np.linalg.norm(w.mean(axis=0)))
                        print(f"\nQuiet level {quiet:.4f} g.  HIGH limit set to {limit:.4f} g.")
                        print(f"Sensor check: gravity reads {gravity:.2f} g (should be about 1.00), "
                              f"{rate} samples/s (should be about 1000).\n")
                    continue

                if state == "LOW" and level > limit:
                    state = "HIGH"
                elif state == "HIGH" and level < RELEASE * limit:
                    state = "LOW"

                print(f"\rvibration {level:6.3f} g   peak {peak:6.3f} g   {bar(level)}   "
                      f"{state:<4}   (limit {limit:.3f} g)   {rate:4d} samples/s   lost packets {lost}   ",
                      end="", flush=True)

        if time.time() - rate_start >= 1.0:
            rate, got, rate_start = int(got / (time.time() - rate_start)), 0, time.time()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
