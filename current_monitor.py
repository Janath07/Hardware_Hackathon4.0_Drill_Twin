"""Current monitor: shows the motor current and whether it is HIGH or LOW.

Needs only standard Python (no extra libraries).  Works with current_c3.ino sending UDP to port 5005.

  python current_monitor.py          learn the zero, then the idle current, then show HIGH / LOW
  python current_monitor.py 1.2      use a fixed HIGH limit of 1.2 A (still learns the zero first)

Steps at the start (the screen tells you when):
  1. Motor OFF, 3 seconds: the program measures the zero-current voltage.
  2. A few seconds to switch the motor ON (not drilling).
  3. Motor running idle, 3 seconds: the program learns the normal idle current.
Press Ctrl+C to stop.
"""
import socket
import statistics
import struct
import sys
import time

PORT = 5005
DIVIDER_RATIO = 0.5          # 10k + 10k divider: the pin sees half of the sensor output
SENSITIVITY = 0.185          # volts per amp: 5 A module 0.185, 20 A module 0.100, 30 A module 0.066
SHOW_MAGNITUDE = True        # True: always positive (direction does not matter for load)
DEADBAND_A = 0.03            # smaller values are shown as 0

ZERO_SECONDS = 3.0           # motor OFF while the zero is measured
WAIT_SECONDS = 5.0           # time to switch the motor ON
IDLE_SECONDS = 3.0           # motor idle while the normal current is learned
IDLE_TIMES = 1.5             # HIGH when more than 1.5 x the idle current ...
MIN_RISE_A = 0.15            # ... and at least this much above idle
RELEASE = 0.8                # goes back to LOW only below 80 % of the way to the limit (stops flicker)
BAR_FULL_A = 3.0             # the bar is full at this current (only for the picture)
PACKET_MS = 20               # the board sends one packet every 20 ms
AVERAGE = 5                  # packets averaged for each displayed value (0.1 s)


def read_packets(data):
    """Take the current readings out of one UDP datagram: list of (millis, pin_mV)."""
    found, i = [], 0
    while True:
        i = data.find(b"\xa5\x5a", i)
        if i < 0 or len(data) - i < 9:
            return found
        kind, length, millis = struct.unpack_from("<cHI", data, i + 2)
        if length > 1024 or len(data) - i < 9 + length:
            i += 2
            continue
        if kind == b"C" and length == 4:
            pin_mv, _temp = struct.unpack_from("<Hh", data, i + 9)
            found.append((millis, pin_mv))
        i += 9 + length


def sensor_volts(pin_mv):
    return pin_mv / 1000.0 / DIVIDER_RATIO          # undo the divider


def bar(amps):
    n = int(round(min(amps / BAR_FULL_A, 1.0) * 20))
    return "[" + "#" * n + "-" * (20 - n) + "]"


def main():
    fixed = float(sys.argv[1]) if len(sys.argv) > 1 else None

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    sock.bind(("", PORT))
    sock.settimeout(0.5)
    print(f"Listening on UDP port {PORT}. Waiting for the board ...")

    phase = "zero"                  # zero -> wait -> idle -> run
    phase_start = None
    zero_volts, zero_list, idle_list = 2.5, [], []
    limit, state = fixed, "LOW"
    recent, last_ms, lost = [], None, 0
    got, rate, rate_start = 0, 0, time.time()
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

        for millis, pin_mv in read_packets(data):
            if last_ms is not None and millis != 0:
                gap = (millis - last_ms) & 0xFFFFFFFF
                if PACKET_MS * 2 < gap < 5000:
                    lost += int(gap / PACKET_MS) - 1
            last_ms = millis
            got += 1
            volts = sensor_volts(pin_mv)
            recent = (recent + [volts])[-AVERAGE:]
            if len(recent) < AVERAGE:
                continue
            v = sum(recent) / len(recent)
            now = time.time()
            phase_start = phase_start or now
            elapsed = now - phase_start

            if phase == "zero":
                zero_list.append(v)
                print(f"\rStep 1: motor OFF. Measuring the zero ... {max(ZERO_SECONDS - elapsed, 0):.1f} s   "
                      f"sensor {v:.3f} V      ", end="")
                if elapsed >= ZERO_SECONDS:
                    zero_volts = statistics.median(zero_list)
                    print(f"\nZero point: {zero_volts:.3f} V "
                          f"({'normal' if 2.2 <= zero_volts <= 2.8 else 'LOOKS WRONG: check the 5 V supply and the divider'}).")
                    if fixed is not None:
                        phase = "run"
                        print(f"Fixed HIGH limit: {limit:.2f} A\n")
                    else:
                        phase, phase_start = "wait", None
                continue

            amps = (v - zero_volts) / SENSITIVITY
            if abs(amps) < DEADBAND_A:
                amps = 0.0
            if SHOW_MAGNITUDE:
                amps = abs(amps)

            if phase == "wait":
                print(f"\rStep 2: switch the motor ON now (not drilling) ... {max(WAIT_SECONDS - elapsed, 0):.1f} s   "
                      f"current {amps:5.2f} A      ", end="")
                if elapsed >= WAIT_SECONDS:
                    phase, phase_start = "idle", None
                continue

            if phase == "idle":
                idle_list.append(amps)
                print(f"\rStep 3: motor idle. Learning the normal current ... {max(IDLE_SECONDS - elapsed, 0):.1f} s   "
                      f"current {amps:5.2f} A      ", end="")
                if elapsed >= IDLE_SECONDS:
                    idle = statistics.median(idle_list)
                    limit = max(IDLE_TIMES * idle, idle + MIN_RISE_A)
                    phase = "run"
                    print(f"\nIdle current {idle:.2f} A.  HIGH limit set to {limit:.2f} A.\n")
                continue

            # phase == "run"
            if state == "LOW" and amps > limit:
                state = "HIGH"
            elif state == "HIGH" and amps < RELEASE * limit:
                state = "LOW"
            print(f"\rcurrent {amps:5.2f} A ({amps * 1000:5.0f} mA)   {bar(amps)}   {state:<4}   "
                  f"(limit {limit:.2f} A)   sensor {v:.3f} V   {rate:3d} packets/s   lost {lost}   ",
                  end="", flush=True)

        if time.time() - rate_start >= 1.0:
            rate, got, rate_start = int(got / (time.time() - rate_start)), 0, time.time()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
