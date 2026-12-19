"""Drill sound monitor for the laptop. Standard library only.

Receives the 'M' packets (rms, peak, crossings) that mic_send_c3.ino sends by UDP (port 5005)
and says NORMAL, CHIRPING or BREAKING, using the same rules as the Serial Monitor sketch.

  python mic_monitor.py

Keep the room quiet and the drill OFF for the first 3 seconds while it learns the quiet level.
"""
import socket
import struct
import time

PORT = 5005
LOUD_TIMES = 1.6          # loud = more than this many times the quiet level
LEARN_SECONDS = 3.0
WINDOW_S = 0.05           # one packet = 50 ms of sound
SHOW_LEVELS = True        # print the live numbers 5 times a second, to tune
NAMES = ["QUIET", "NORMAL DRILLING", "CHIRPING (squeal, bit is rubbing or worn)",
         "BREAKING (sudden loud crack)"]


def read_frames(data):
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


def main():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("", PORT))
    sock.settimeout(1.0)
    print(f"Waiting for the microphone board on UDP port {PORT} ...  (Ctrl+C to stop)")

    learn_start = None
    learn_sum, learn_n = 0.0, 0
    noise = None
    normal = 0.0
    chirp = 0
    last_state = -1
    last_line = last_levels = 0.0
    last_ms, lost = None, 0
    try:
        while True:
            try:
                data, _ = sock.recvfrom(2048)
            except socket.timeout:
                continue
            for kind, millis, payload in read_frames(data):
                if kind != "M" or len(payload) < 6:
                    continue
                rms, peak, crossings = struct.unpack("<HHH", payload[:6])
                pitch = crossings / 2.0 / WINDOW_S
                if last_ms is not None:
                    gap = (millis - last_ms) & 0xFFFFFFFF
                    if 90 < gap < 5000:
                        lost += int(gap / 55) - 1
                last_ms = millis
                now = time.time()

                if noise is None:                               # learning the quiet room
                    if learn_start is None:
                        learn_start = now
                        print("Learning the quiet room (3 s)... drill OFF")
                    learn_sum += rms
                    learn_n += 1
                    if now - learn_start >= LEARN_SECONDS:
                        noise = max(5.0, learn_sum / learn_n)
                        print(f"Quiet level = {noise:.0f}. Now start the drill.")
                    continue

                loud = rms > LOUD_TIMES * noise
                state = 1 if loud else 0
                reference = max(normal, LOUD_TIMES * noise)
                if loud and peak > 4 * reference and rms > 2.5 * reference:
                    state = 3                                   # sudden jump
                if state != 3 and loud and pitch > 2000 and rms > 1.2 * normal:
                    chirp += 1
                else:
                    chirp = 0
                if chirp >= 3:
                    state = 2                                   # high pitch for 150 ms in a row
                if state == 1:
                    normal = rms if normal == 0 else normal + (rms - normal) * 0.05
                if not loud:
                    normal *= 0.999

                if SHOW_LEVELS and now - last_levels > 0.2:
                    last_levels = now
                    print(f"  level {rms:4d} (quiet {noise:.0f}, loud above {LOUD_TIMES * noise:.0f})  peak {peak:4d}")
                if state != last_state or now - last_line > 1.0:
                    last_line = now
                    print(f"{NAMES[state]:<45} loudness {rms:4d}   pitch {pitch:4.0f} Hz   lost packets {lost}")
                    last_state = state
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
