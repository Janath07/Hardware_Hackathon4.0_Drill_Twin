# GOOD or BAD drill bit, from the ESP32-CAM (run cam_udp.ino on the camera).
#   python bit_check.py 1.2mm
# Keys in the picture window:
#   r = this is a GOOD bit, remember it (do it 8 times, turning the bit a little each time)
#   c = check the bit now        x = forget the good photos        q = quit
import glob, os, socket, sys, time
import cv2
import numpy as np

NEED = 8                                  # good photos needed before checking


def box_of(image):
    h, w = image.shape[:2]                # the green box: middle of the picture
    return w * 3 // 10, h // 10, w * 7 // 10, h * 9 // 10


def measure(image):
    """Find the dark bit on the bright background inside the box, and measure its outline."""
    x0, y0, x1, y1 = box_of(image)
    grey = cv2.GaussianBlur(cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY), (3, 3), 0)
    level, mask = cv2.threshold(grey, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    dark, light = grey[mask > 0], grey[mask == 0]
    if not len(dark) or not len(light) or light.mean() - dark.mean() < 50:
        return None, "no clear bit: use a white, well-lit background"
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    bottom = set(labels[-3:].ravel()) - {0}          # the bit must come in from the bottom
    if not bottom:
        return None, "the bit must enter the green box from the bottom"
    bit = labels == max(bottom, key=lambda i: stats[i, cv2.CC_STAT_AREA])
    rows = np.where(bit.sum(1) >= 2)[0]
    tip, length = rows[0], len(bit) - rows[0]
    if tip < 3:
        return None, "the tip is outside the box: move the bit down"
    if length < 40:
        return None, "too little of the bit is visible"
    upper = bit[tip:tip + int(0.6 * length)]         # the part near the tip
    ys, xs = np.nonzero(upper)
    lean = np.degrees(np.arctan(np.polyfit(ys, xs, 1)[0]))
    return dict(mask=bit, tip=tip, length=length, lean=lean, upper=upper, centre=xs.mean()), ""


def difference(a, b):
    """Share of the tip-part outline that does not match, after lining the two up."""
    rows = min(len(a["upper"]), len(b["upper"]))
    one, two = a["upper"][:rows], b["upper"][:rows]
    shift = int(round(a["centre"] - b["centre"]))
    two = np.roll(two, shift, axis=1)
    return (one ^ two).sum() / max(one.sum(), 1)


def compare(bit, goods):
    return (abs(bit["length"] - np.median([g["length"] for g in goods])),
            min(difference(bit, g) for g in goods),
            abs(bit["lean"] - np.median([g["lean"] for g in goods])))


def limits(goods):
    """How much do the good photos differ among themselves? Allow 1.5 times that."""
    scores = np.array([compare(g, goods[:i] + goods[i + 1:]) for i, g in enumerate(goods)])
    return np.maximum(1.5 * scores.max(0), [4, 0.10, 2.0])   # pixels, share, degrees


def judge(bit, goods):
    values, allowed = compare(bit, goods), limits(goods)
    names = ["length changed (broken tip?)", "tip shape differs (chip or wear?)", "leaning (bent?)"]
    faults = [n for n, v, a in zip(names, values, allowed) if v > a]
    detail = (f"length {values[0]:.0f}/{allowed[0]:.0f} px, shape {values[1]*100:.0f}/{allowed[1]*100:.0f} %, "
              f"lean {values[2]:.1f}/{allowed[2]:.1f} deg")
    return faults, detail


def pictures():
    """Yield pictures from the camera (None while waiting)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    sock.bind(("", 5006))
    sock.settimeout(0.05)
    number, pieces = None, {}
    while True:
        image = None
        try:
            p = sock.recv(2048)
            if p[0] != number:
                number, pieces = p[0], {}
            pieces[p[1]] = p[3:]
            if len(pieces) == p[2]:
                data = b"".join(pieces[i] for i in range(p[2]))
                image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
                pieces = {}
        except socket.timeout:
            pass
        yield image


def main():
    size = sys.argv[1] if len(sys.argv) > 1 else "1.2mm"
    folder = os.path.join("bit_refs", size)
    os.makedirs(folder, exist_ok=True)
    os.makedirs("bit_results", exist_ok=True)
    goods = [m for m, _ in (measure(cv2.imread(f)) for f in sorted(glob.glob(folder + "/*.png"))) if m]
    print(f"Bit size {size}: {len(goods)} good photos saved. r = good, c = check, x = forget, q = quit")
    latest, result, colour = None, "", (0, 255, 0)
    for image in pictures():
        if image is not None:
            latest = image
            view = image.copy()
            x0, y0, x1, y1 = box_of(view)
            cv2.rectangle(view, (x0, y0), (x1, y1), (0, 255, 0), 1)
            found, _ = measure(image)
            if found:                                      # red outline = what the program sees
                edges, _h = cv2.findContours(found["mask"].astype(np.uint8), cv2.RETR_EXTERNAL,
                                             cv2.CHAIN_APPROX_SIMPLE)
                cv2.drawContours(view, edges, -1, (0, 0, 255), 1, offset=(x0, y0))
            if view.shape[1] < 640:
                view = cv2.resize(view, None, fx=2, fy=2)
            cv2.putText(view, result, (10, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.9, colour, 2)
            cv2.imshow("bit check", view)
        key = cv2.waitKey(1) & 0xFF
        if key == ord("q"):
            break
        if key == ord("x"):
            for f in glob.glob(folder + "/*.png"):
                os.remove(f)
            goods, result = [], ""
            print("Good photos forgotten.")
        if key not in (ord("r"), ord("c")) or latest is None:
            continue
        bit, problem = measure(latest)
        if bit is None:
            print("Not used:", problem)
        elif key == ord("r"):
            goods.append(bit)
            cv2.imwrite(f"{folder}/{time.time_ns()}.png", latest)
            result, colour = f"saved good photo {len(goods)}", (0, 255, 0)
            print(result)
        elif len(goods) < NEED:
            print(f"First save {NEED} good photos with r (you have {len(goods)}).")
        else:
            faults, detail = judge(bit, goods)
            result, colour = ("BAD", (0, 0, 255)) if faults else ("GOOD", (0, 255, 0))
            print(result, "-", ", ".join(faults) or "matches the good bit", "|", detail)
            cv2.imwrite(f"bit_results/{size}_{result}_{time.strftime('%H%M%S')}.png", latest)


if __name__ == "__main__":
    main()
