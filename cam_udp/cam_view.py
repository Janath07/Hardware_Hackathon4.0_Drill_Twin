# Show the pictures sent by cam_udp.ino.   s = save a photo,  q = quit
import socket, time
import cv2
import numpy as np

sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
sock.bind(("", 5006))
sock.settimeout(0.05)
print("Waiting for pictures... (click the picture window, then q to quit)")

number, pieces, picture = None, {}, None
count, last = 0, time.time()
while True:
    try:
        packet = sock.recv(2048)
    except socket.timeout:
        packet = b""
    if len(packet) > 3:
        if packet[0] != number:                    # a new picture has started
            number, pieces = packet[0], {}
        pieces[packet[1]] = packet[3:]
        if len(pieces) == packet[2]:               # all pieces arrived
            data = b"".join(pieces[i] for i in range(packet[2]))
            image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            pieces = {}
            if image is not None:
                picture, count = image, count + 1
                cv2.imshow("ESP32-CAM", cv2.resize(picture, None, fx=2, fy=2))
    if time.time() - last >= 2:
        print(f"{count / (time.time() - last):.1f} pictures per second")
        count, last = 0, time.time()
    key = cv2.waitKey(1) & 0xFF
    if key == ord("q"):
        break
    if key == ord("s") and picture is not None:
        name = time.strftime("bit_%H%M%S.jpg")
        cv2.imwrite(name, picture)
        print("saved", name)
