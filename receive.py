# Step 1: only receive data from the ESP32 and show it. No model, no alerts.
import socket, struct, time

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("", 5005))
sock.settimeout(1.0)
print("Waiting for data... (Ctrl+C to stop)")

samples = []
last = time.time()
while True:
    try:
        packet = sock.recv(2048)
        if packet[:3] == b"\xa5\x5aV":              # 9-byte header, then the data
            data = packet[9:]
            for i in range(0, len(data) - 5, 6):    # 6 bytes = x, y, z
                x, y, z = struct.unpack(">hhh", data[i:i + 6])
                samples.append((x / 4096, y / 4096, z / 4096))
    except socket.timeout:
        pass

    if time.time() - last >= 1:
        if samples:
            x, y, z = samples[-1]
            print(f"{len(samples):5d} samples/s    x={x:+.3f}  y={y:+.3f}  z={z:+.3f}")
        else:
            print("no data")
        samples, last = [], time.time()
