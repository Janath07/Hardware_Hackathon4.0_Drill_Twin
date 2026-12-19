"""Temperature monitor (DHT11) for the laptop. Standard library only.

Receives the 'T' packets that temp_c3.ino sends by UDP (port 5005) and prints the temperature.

  python temp_monitor.py

Each line shows the temperature, the change since the first reading, and how many
readings arrived. If nothing arrives for 6 seconds it says so.
"""
import socket
import struct
import time

PORT = 5005
SILENCE_SECONDS = 6          # say "no data" after this long without a packet


def read_frames(data):
    """Yield (type, millis, payload) for every complete frame inside one UDP packet."""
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
    print(f"Waiting for the temperature board on UDP port {PORT} ...  (Ctrl+C to stop)")

    first = None
    count = 0
    last_seen = time.time()
    told_silent = False
    try:
        while True:
            try:
                data, _ = sock.recvfrom(2048)
            except socket.timeout:
                if count and time.time() - last_seen > SILENCE_SECONDS and not told_silent:
                    print("no temperature data for a while: check the board, Wi-Fi and LAPTOP_IP")
                    told_silent = True
                continue
            for kind, millis, payload in read_frames(data):
                if kind != "T" or len(payload) < 2:
                    continue                                  # packets from other sensors
                tenths = struct.unpack("<h", payload[:2])[0]
                temp = tenths / 10.0
                if first is None:
                    first = temp
                count += 1
                last_seen = time.time()
                told_silent = False
                print(f"temperature {temp:5.1f} C   change {temp - first:+.1f} C   readings {count}")
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
