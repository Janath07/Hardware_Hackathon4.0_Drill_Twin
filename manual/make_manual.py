import qrcode, cv2
from qrcode.constants import ERROR_CORRECT_M
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph, Frame, Spacer, KeepTogether
from reportlab.lib.styles import ParagraphStyle

# 1. What the phone shows after scanning: plain text, works with no internet.
TEXT = """DRILL TWIN QUICK GUIDE
1 Power the boards by USB. Laptop and boards on the same Wi-Fi.
2 Laptop: python current_web.py
3 Browser: http://127.0.0.1:8000
4 Motor OFF 3 s, then ON 5 s (not drilling), idle 3 s.
5 LOW = normal. HIGH = above learned limit: stop, check the bit.
Learn again = repeat step 4.
SAFETY: low-voltage DC only, never mains."""

qr = qrcode.QRCode(error_correction=ERROR_CORRECT_M, box_size=12, border=4)
qr.add_data(TEXT); qr.make(fit=True)
img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
img.save("drill_twin_manual_qr.png")
print("QR version", qr.version, "chars", len(TEXT))

# 2. Check that the picture really decodes back to the same text.
dec, _, _ = cv2.QRCodeDetector().detectAndDecode(cv2.imread("drill_twin_manual_qr.png"))
print("decodes identical:", dec == TEXT)

# 3. Printable A4 sheet with the QR and the full manual.
W, H = A4
c = canvas.Canvas("Drill Twin user manual.pdf", pagesize=A4)
c.setTitle("Drill Twin user manual")
ink, accent, dim = colors.HexColor("#1b1b1f"), colors.HexColor("#c4573a"), colors.HexColor("#6b6b73")
c.setFillColor(accent); c.rect(0, H-26*mm, W, 26*mm, stroke=0, fill=1)
c.setFillColor(colors.white); c.setFont("Helvetica-Bold", 22)
c.drawString(18*mm, H-16*mm, "DRILL TWIN  -  User manual")
c.setFont("Helvetica", 10); c.drawString(18*mm, H-22*mm, "Drill bit wear and breakage monitor for PCB drilling")

qs = 52*mm
c.drawImage("drill_twin_manual_qr.png", W-18*mm-qs, H-26*mm-8*mm-qs, qs, qs)
c.setFillColor(dim); c.setFont("Helvetica", 8)
c.drawCentredString(W-18*mm-qs/2, H-26*mm-12*mm-qs, "Scan for the quick guide")

body = ParagraphStyle("b", fontName="Helvetica", fontSize=9, leading=12, textColor=ink)
h = ParagraphStyle("h", fontName="Helvetica-Bold", fontSize=12, leading=16, textColor=accent, spaceBefore=6, spaceAfter=2)
li = ParagraphStyle("li", parent=body, leftIndent=12, bulletIndent=0, spaceAfter=1.5)

def sec(title, items):
    out = [Paragraph(title, h)]
    out += [Paragraph(t, li, bulletText=str(i+1) + ".") for i, t in enumerate(items)]
    return out

def bul(title, items):
    return [Paragraph(title, h)] + [Paragraph(t, li, bulletText="\u2022") for t in items]

story = []
story += [Paragraph("<b>What it does.</b> The monitor watches the drill motor's vibration and current (and temperature) while you drill. "
          "It shows a live value for each and says <b>LOW</b> (normal) or <b>HIGH</b> (above the level it learned). "
          "A camera board can show the drill bit. All calculation runs on the laptop; the small boards only read the sensors.", body)]
story += sec("1  Before you start", [
    "Boards: the Glyph C3 sensor board (vibration sensor, current sensor, temperature sensor) and, if used, the ESP32-CAM.",
    "Power each board from USB. Put the laptop and the boards on the <b>same Wi-Fi network</b>.",
    "The sketch on each board must hold your Wi-Fi name, password and the laptop's IP address. Re-enter the laptop IP if it changes.",
    "Keep the motor supply wiring separate: the 12 V motor supply never touches the board pins."])
story += sec("2  Start the monitor (current sensor)", [
    "On the laptop open a terminal in the project folder and run <font face='Courier'>python current_web.py</font>.",
    "Open <font face='Courier'>http://127.0.0.1:8000</font> in the browser. Only this laptop can open it.",
    "Step 1 of 3: keep the motor <b>OFF</b> for 3 seconds (the page measures the zero point).",
    "Step 2 of 3: switch the motor <b>ON</b> within 5 seconds. Do not drill yet.",
    "Step 3 of 3: let the motor idle for 3 seconds (the page learns the normal current).",
    "The page now says Monitoring. You can start drilling."])
story += sec("3  Vibration only", [
    "Run <font face='Courier'>python vib_monitor.py</font>. Keep the machine still and quiet for the first 3 seconds while it learns the quiet level.",
    "The line shows the vibration in g, a bar, and LOW or HIGH."])
story += bul("4  Reading the screen", [
    "<b>Current</b> and <b>vibration</b>: the live value. The dashed line on the graph is the HIGH limit.",
    "<b>LOW</b> (green): normal. <b>HIGH</b> (red): the value went above the limit learned in the learning step.",
    "<b>packets per second</b> and <b>lost packets</b>: health of the Wi-Fi link. Many lost packets means a weak link.",
    "If you change the motor, the bit size or the machine, press <b>Learn again</b> (motor OFF first)."])
story += bul("5  If something looks wrong", [
    "<b>No data from the board:</b> check the board has power, the Wi-Fi name and password, the laptop IP in the sketch, and that the laptop firewall allows Python on UDP port 5005.",
    "<b>Current reads strange or negative at rest:</b> press Learn again with the motor OFF. A bad zero is the usual cause.",
    "<b>Temperature sensor says no answer:</b> check VCC (3.3 V), GND and the DATA wire.",
    "<b>HIGH keeps appearing at idle:</b> press Learn again with the motor running and not drilling."])
story += bul("6  Safety", [
    "Low-voltage DC only. <b>Never connect mains voltage</b> to the sensors or the boards.",
    "Switch the motor off before touching the bit or the wiring.",
    "HIGH is a warning, not a proof of a broken bit. Stop and look at the bit before continuing."])
story += bul("7  Limits of this version", [
    "The HIGH limits are learned at start-up from your own motor, not factory values. They have been tested with simulated data and need checking on real bits.",
    "No accuracy figure is claimed for real drill bits yet."])

first = story[:6]
Frame(18*mm, H-26*mm-8*mm-qs-6*mm, W-36*mm-qs-6*mm, qs+6*mm, showBoundary=0, leftPadding=0, rightPadding=0, topPadding=0).addFromList(first, c)
# the remaining sections use the full page width below the QR
Frame(18*mm, 14*mm, W-36*mm, H-26*mm-14*mm-qs-12*mm-6*mm, showBoundary=0, leftPadding=0, rightPadding=0).addFromList(first + story[6:], c)
c.setFillColor(dim); c.setFont("Helvetica", 7.5)
c.drawString(18*mm, 8*mm, "Drill Twin - user manual - v1")
c.save()
