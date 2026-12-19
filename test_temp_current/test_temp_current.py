# Test only: show the current and temperature sent by test_temp_current.ino
import socket, struct

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.bind(("", 5005))
sock.settimeout(3.0)
print("Waiting for data... (Ctrl+C to stop)")

while True:
    try:
        packet = sock.recv(2048)
    except socket.timeout:
        print("no data")
        continue
    except KeyboardInterrupt:
        break
    if packet[:3] != b"\xa5\x5aC" or len(packet) != 13:
        continue
    pin_mv, tenths = struct.unpack("<Hh", packet[9:])
    temp = "NO READING" if tenths == -1000 else f"{tenths / 10:.1f} C"
    print(f"current sensor output {pin_mv * 1.5:5.0f} mV    temperature {temp}")
