# Drill Twin documentation video. python video.py <scene>|still <scene> <seconds> <png>
import math, os, subprocess, sys
import numpy as np
import cairocffi as cairo

W, H, FPS = 1280, 720, 30
C = dict(bg=(.067, .067, .075), card=(.11, .11, .12), line=(.2, .2, .22), text=(.925, .925, .933),
         dim=(.62, .62, .65), accent=(.851, .412, .298), green=(.388, .824, .592), amber=(.914, .663, .29),
         red=(.933, .365, .314), blue=(.435, .718, 1.0), purple=(.718, .612, .96), steel=(.86, .88, .9),
         yellow=(.96, .76, .2), pcb=(.12, .38, .27), copper=(.85, .7, .36))
PI = math.pi


def clamp(x, a=0.0, b=1.0): return max(a, min(b, x))
def ease(x): x = clamp(x); return x * x * (3 - 2 * x)
def seg(t, a, b): return clamp((t - a) / (b - a))
def lerp(a, b, x): return a + (b - a) * x
def col(ctx, c, a=1.0): ctx.set_source_rgba(c[0], c[1], c[2], a)


def text(ctx, s, x, y, size=28, c=C["text"], bold=False, align="l", a=1.0):
    ctx.select_font_face("Inter Display" if bold else "Inter", cairo.FONT_SLANT_NORMAL,
                         cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(size)
    adv = ctx.text_extents(s)[4]
    if align == "c": x -= adv / 2
    elif align == "r": x -= adv
    ctx.move_to(x, y); col(ctx, c, a); ctx.show_text(s)


def rrect(ctx, x, y, w, h, r):
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -PI / 2, 0); ctx.arc(x + w - r, y + h - r, r, 0, PI / 2)
    ctx.arc(x + r, y + h - r, r, PI / 2, PI); ctx.arc(x + r, y + r, r, PI, 1.5 * PI); ctx.close_path()


def panel(ctx, x, y, w, h, r=18, fill=C["card"], stroke=C["line"], a=1.0, lw=1.5):
    rrect(ctx, x, y, w, h, r); col(ctx, fill, a); ctx.fill_preserve()
    col(ctx, stroke, a); ctx.set_line_width(lw); ctx.stroke()


def line(ctx, pts, c, lw=2, a=1.0, dash=None):
    ctx.set_line_width(lw); col(ctx, c, a)
    ctx.set_dash(dash or [])
    ctx.move_to(*pts[0])
    for p in pts[1:]: ctx.line_to(*p)
    ctx.stroke(); ctx.set_dash([])


def circle(ctx, x, y, r, c, a=1.0, fill=True, lw=2):
    ctx.new_sub_path(); ctx.arc(x, y, r, 0, 2 * PI); col(ctx, c, a)
    if fill: ctx.fill()
    else: ctx.set_line_width(lw); ctx.stroke()


def glow(ctx, x, y, r, c, a=1.0):
    g = cairo.RadialGradient(x, y, 0, x, y, r)
    g.add_color_stop_rgba(0, c[0], c[1], c[2], .6 * a); g.add_color_stop_rgba(1, c[0], c[1], c[2], 0)
    ctx.set_source(g); ctx.new_sub_path(); ctx.arc(x, y, r, 0, 2 * PI); ctx.fill()


def drill_bit(ctx, x, y0, y1, w, phase, c=C["steel"], a=1.0, tip=True):
    tl = w * 1.1 if tip else 0
    ctx.save(); col(ctx, c, a)
    ctx.move_to(x - w / 2, y0); ctx.line_to(x + w / 2, y0); ctx.line_to(x + w / 2, y1 - tl)
    if tip: ctx.line_to(x, y1)
    else: ctx.line_to(x + w / 2, y1); ctx.line_to(x - w / 2, y1)
    ctx.line_to(x - w / 2, y1 - tl); ctx.close_path(); ctx.fill()
    ctx.rectangle(x - w / 2, y0, w, max(1, y1 - y0)); ctx.clip()
    ctx.set_line_width(max(1.5, w / 6)); col(ctx, (.18, .18, .22), a * .8)
    step = max(7, w * 0.9)
    yy = y0 - step + (phase % 1) * step
    while yy < y1:
        ctx.move_to(x - w / 2, yy); ctx.line_to(x + w / 2, yy + w * .55); ctx.stroke(); yy += step
    ctx.restore()


def pcb_board(ctx, x, y, w, h, a=1.0):
    rrect(ctx, x, y, w, h, 8); col(ctx, C["pcb"], a); ctx.fill_preserve()
    col(ctx, (.07, .25, .18), a); ctx.set_line_width(2); ctx.stroke()


def hole(ctx, x, y, r=10, state="ok", a=1.0):
    if state == "ok":
        circle(ctx, x, y, r + 4, C["copper"], a); circle(ctx, x, y, r - 1, (.03, .08, .06), a)
    else:
        circle(ctx, x, y, r + 2, C["red"], a, fill=False, lw=2.5)
        line(ctx, [(x - r, y - r), (x + r, y + r)], C["red"], 3, a); line(ctx, [(x - r, y + r), (x + r, y - r)], C["red"], 3, a)


def chrome(ctx, t, dur, idx, caption=None, cap_from=0.3, note=None):
    text(ctx, "DRILL", 48, 62, 30, C["text"], True); text(ctx, "TWIN", 48 + 78, 62, 30, C["accent"], True)
    for i in range(7):
        circle(ctx, 1280 - 60 - (6 - i) * 24, 52, 6, C["accent"] if i == idx else C["line"])
    if caption:
        a = ease(seg(t, cap_from, cap_from + .4))
        text(ctx, caption, 640, 688, 28, C["text"], False, "c", a)
    if note:
        text(ctx, note, 1232, 710, 17, C["dim"], False, "r", .9)


def word(ctx, s, x, y, size, c, a=1.0, align="c"):
    text(ctx, s, x, y, size, c, True, align, a)


# ---------------------------------------------------------------- scenes
def s1(ctx, t, dur):
    a = ease(seg(t, .2, 1.0))
    text(ctx, "DRILL", 140, 360, 150, C["text"], True, "l", a)
    text(ctx, "TWIN", 140 + 440, 360, 150, C["accent"], True, "l", a)
    text(ctx, "Drill bit wear and breakage detection", 146, 430, 44, C["text"], True, "l", ease(seg(t, .8, 1.6)))
    text(ctx, "A retrofit monitor for PCB drilling machines", 146, 480, 30, C["dim"], False, "l", ease(seg(t, 1.2, 2.0)))
    text(ctx, "vibration  \u00b7  current  \u00b7  sound  \u00b7  temperature  \u00b7  camera", 146, 530, 26, C["dim"], False, "l", ease(seg(t, 1.6, 2.4)))
    # a bit drilling into a board on the right
    cyc = (t * 0.9) % 1
    dy = 70 * (0.5 - 0.5 * math.cos(2 * PI * cyc))
    bx = 1040
    pcb_board(ctx, bx - 130, 520, 260, 26)
    glow(ctx, bx, 516, 60, C["accent"], .5 * math.sin(PI * cyc) ** 2)
    drill_bit(ctx, bx, 140 + dy, 440 + dy, 34, t * 2.2, a=a)
    ctx.rectangle(bx - 30, 80 + dy, 60, 70); col(ctx, C["yellow"], a); ctx.fill()


def s2(ctx, t, dur):
    chrome(ctx, t, dur, 0, "A worn or broken bit can go unnoticed until a whole batch is ruined.", 0.4)
    text(ctx, "The problem", 80, 150, 54, C["text"], True)
    for i, (s, c) in enumerate([("Missing holes", C["red"]), ("Wrong hole size", C["amber"]), ("Rejected batches", C["red"])]):
        a = ease(seg(t, .5 + i * .9, 1.1 + i * .9))
        circle(ctx, 96, 232 + i * 74, 9, c, a); text(ctx, s, 124, 242 + i * 74, 34, C["text"], False, "l", a)
    # PCB strip
    x0, step, n, y = 590, 62, 10, 450
    pcb_board(ctx, x0 - 40, y - 60, n * step + 20, 120)
    t0, per = 0.9, 0.42
    broken_at = 6
    for k in range(n):
        hx = x0 + k * step
        done = t > t0 + k * per + per * .5
        if k < broken_at:
            if done: hole(ctx, hx, y)
        else:
            if t > t0 + broken_at * per + 0.9 + (k - broken_at) * .22: hole(ctx, hx, y, 10, "missing", ease(seg(t, t0 + broken_at * per + .9 + (k - broken_at) * .22, t0 + broken_at * per + 1.3 + (k - broken_at) * .22)))
            else:
                ctx.set_dash([4, 4]); circle(ctx, hx, y, 12, C["dim"], .5, False, 1.5); ctx.set_dash([])
    # the bit
    k = min(int((t - t0) / per), broken_at) if t > t0 else 0
    ph = ((t - t0) / per) % 1 if t > t0 else 0
    hx = x0 + min(k, broken_at) * step
    broke = t > t0 + broken_at * per + 0.25
    if t <= t0 + broken_at * per + .25:
        down = math.sin(PI * ph) if k < broken_at else math.sin(PI * min(1, ph * 2) / 2)
        tipy = 330 + 110 * down
        drill_bit(ctx, hx, tipy - 150, tipy, 20, t * 3)
        ctx.rectangle(hx - 22, tipy - 190, 44, 44); col(ctx, C["yellow"], .95); ctx.fill()
    else:
        tb = t - (t0 + broken_at * per + .25)
        tipy = 330 + 110 * .8
        drill_bit(ctx, hx, tipy - 150, tipy - 28, 20, 0, tip=False)
        ctx.rectangle(hx - 22, tipy - 190, 44, 44); col(ctx, C["yellow"], .95); ctx.fill()
        fy, fx, rot = tipy - 28 + 220 * tb * tb, hx + 30 * tb, tb * 6
        if fy < 600:
            ctx.save(); ctx.translate(fx, fy); ctx.rotate(rot); drill_bit(ctx, 0, -14, 14, 20, 0, a=ease(1 - seg(tb, .6, .9))); ctx.restore()
        glow(ctx, hx, tipy - 28, 90, C["red"], 1 - seg(tb, 0, .7))
        word(ctx, "BIT BROKEN", hx + 150, 330, 30, C["red"], ease(seg(tb, .1, .5)))
    if t > t0 + broken_at * per + 1.6:
        text(ctx, "and nobody notices", x0 + n * step / 2 - 40, y + 110, 30, C["red"], False, "c", ease(seg(t, t0 + broken_at * per + 1.6, t0 + broken_at * per + 2.2)))


def machine(ctx, t, cx, dyamp=48, marks=(), pulse=0.0):
    """A simple drill press. Returns anchor points of the sensors."""
    cyc = (t * 0.8) % 1
    dy = dyamp * (0.5 - 0.5 * math.cos(2 * PI * cyc))
    shake = math.sin(t * 90) * 1.2
    # base and column
    rrect(ctx, cx - 190, 604, 380, 26, 6); col(ctx, (.3, .3, .33)); ctx.fill()
    ctx.rectangle(cx - 24, 150, 48, 460); col(ctx, (.42, .43, .47)); ctx.fill()
    ctx.rectangle(cx - 24, 150, 10, 460); col(ctx, (.52, .53, .57)); ctx.fill()
    # PCB and the small camera board looking at the bit
    pcb_board(ctx, cx - 120, 566, 240, 16)
    rrect(ctx, cx - 190, 500, 62, 40, 6); col(ctx, (.2, .5, .38)); ctx.fill()
    circle(ctx, cx - 128, 520, 10, (.08, .08, .1)); circle(ctx, cx - 128, 520, 5, C["blue"])
    # head + motor + chuck + bit
    ctx.save(); ctx.translate(shake, dy)
    rrect(ctx, cx - 78, 222, 156, 92, 8); col(ctx, C["yellow"]); ctx.fill()
    rrect(ctx, cx + 78, 240, 92, 66, 8); col(ctx, (.78, .79, .82)); ctx.fill()
    ctx.rectangle(cx - 15, 314, 30, 26); col(ctx, (.55, .56, .6)); ctx.fill()
    drill_bit(ctx, cx, 340, 505, 15, t * 2.0)
    ctx.restore()
    tip = 505 + dy
    if tip > 548: glow(ctx, cx, 556, 50, C["accent"], clamp((tip - 548) / 6) * .8)
    return dict(head=(cx + 50 + shake, 240 + dy), motor=(cx + 125 + shake, 273 + dy), bit=(cx + 14 + shake, 440 + dy),
                column=(cx + 24, 470), cam=(cx - 160, 520))


def s3(ctx, t, dur):
    chrome(ctx, t, dur, 1, "Sensors are added to the machine. Nothing inside it is changed.", 0.3)
    cx = 640
    pts = machine(ctx, t, cx)
    items = [  # key, label, sub, colour, side, y, anchor, time
        ("head", "MPU6050", "vibration", C["blue"], "r", 190, 1.0),
        ("motor", "ACS712", "motor current", C["amber"], "r", 300, 2.2),
        ("column", "DHT11", "temperature", C["accent"], "r", 410, 3.4),
        ("bit", "Microphone", "drilling sound", C["purple"], "l", 250, 4.6),
        ("cam", "ESP32-CAM", "bit and hole images", C["green"], "l", 460, 5.8)]
    for key, name, sub, c, side, y, t0 in items:
        a = ease(seg(t, t0, t0 + .5)); ax, ay = pts[key]
        lx = 880 if side == "r" else 400
        px = lx if side == "r" else lx - 340
        pw = 340
        grow = ease(seg(t, t0, t0 + .7))
        ex = lerp(ax, lx, grow); ey = lerp(ay, y, grow)
        line(ctx, [(ax, ay), (ex, ey)], c, 2.5, a)
        pulse = .5 + .5 * math.sin((t - t0) * 6)
        glow(ctx, ax, ay, 26, c, a * (.5 + .5 * pulse)); circle(ctx, ax, ay, 8, c, a)
        panel(ctx, px if side == "r" else 60, y - 34, pw if side == "r" else 340, 68, 14, a=a)
        bx = px + 22 if side == "r" else 60 + 22
        circle(ctx, bx, y, 8, c, a)
        text(ctx, name, bx + 20, y - 4, 26, C["text"], True, "l", a); text(ctx, sub, bx + 20, y + 24, 20, C["dim"], False, "l", a)


def s4(ctx, t, dur):
    chrome(ctx, t, dur, 2, "Readings travel over Wi-Fi. All calculation runs on the laptop.", 0.3)
    A = ease(seg(t, .2, .8))
    panel(ctx, 60, 190, 340, 220, a=A); text(ctx, "ESP32 sensor board", 90, 238, 28, C["text"], True, "l", A)
    for i, (s, c) in enumerate([("vibration", C["blue"]), ("motor current", C["amber"]), ("sound", C["purple"]), ("temperature", C["accent"])]):
        circle(ctx, 98, 276 + i * 32, 6, c, A); text(ctx, s, 116, 283 + i * 32, 22, C["dim"], False, "l", A)
    panel(ctx, 60, 440, 340, 110, a=A); text(ctx, "ESP32-CAM", 90, 488, 28, C["text"], True, "l", A)
    circle(ctx, 98, 520, 6, C["green"], A); text(ctx, "bit and hole pictures", 116, 527, 22, C["dim"], False, "l", A)
    B = ease(seg(t, 1.0, 1.6))
    panel(ctx, 520, 170, 330, 400, a=B, stroke=C["accent"], lw=2.5); text(ctx, "Laptop", 552, 222, 34, C["text"], True, "l", B)
    text(ctx, "Python program", 552, 252, 20, C["dim"], False, "l", B)
    for i, s in enumerate(["Learns a healthy signature", "Compares every hole", "Decides ok / watch / damage", "Shows it and alerts"]):
        a = ease(seg(t, 2.2 + i * .5, 2.7 + i * .5))
        text(ctx, "\u2022 " + s, 552, 310 + i * 56, 20, C["text"], False, "l", a)
    Cc = ease(seg(t, 1.8, 2.4))
    panel(ctx, 960, 260, 260, 220, a=Cc); rrect(ctx, 978, 280, 224, 130, 8); col(ctx, (.07, .07, .08), Cc); ctx.fill()
    rrect(ctx, 990, 292, 100, 56, 6); col(ctx, C["green"], Cc * (.8 + .2 * math.sin(t * 3))); ctx.fill()
    for i in range(3): ctx.rectangle(1100, 296 + i * 18, 90 - i * 20, 8); col(ctx, C["line"], Cc); ctx.fill()
    word(ctx, "Dashboard", 1090, 450, 26, C["text"], Cc)
    # moving packets
    wa = ease(seg(t, 1.2, 1.8))
    for (y0, y1) in [(300, 330), (495, 450)]:
        line(ctx, [(400, y0), (520, y1)], C["line"], 2, wa)
        for k in range(4):
            u = ((t * 1.1 + k / 4) % 1)
            circle(ctx, lerp(400, 520, u), lerp(y0, y1, u), 6, C["blue"], wa * (1 - abs(u - .5) * 1.2))
    line(ctx, [(850, 370), (960, 370)], C["line"], 2, Cc)
    for k in range(3):
        u = ((t * 1.1 + k / 3) % 1); circle(ctx, lerp(850, 960, u), 370, 6, C["green"], Cc * (1 - abs(u - .5) * 1.2))
    text(ctx, "Wi-Fi (UDP)", 446, 236, 22, C["blue"], True, "c", wa)
    text(ctx, "All calculation happens here", 685, 612, 24, C["accent"], True, "c", ease(seg(t, 3.0, 3.8)))


# ---- scene 5: the decision, from synthetic illustrative signals
SR = 200
def s5_data():
    ev = []
    for i in range(30): ev.append((0.3 + i * .11, .07, .5 + .04 * ((i * 7) % 5) / 5 - .02, 30))
    amps = [.5, .5, .52, .5, .55, .55, .6, .6, .7, .8, .9, 1.0, 1.05, 1.1]
    for j, a in enumerate(amps): ev.append((4.0 + j * .28, .16, a, 30 if j < 8 else 50 + 3 * (j - 8)))
    ev.append((8.5, .30, 2.4, 22))
    n = int(11.5 * SR); sig = np.random.default_rng(3).normal(0, .03, n)
    for t0, d, a, f in ev:
        i0, i1 = int(t0 * SR), int((t0 + d) * SR); u = (np.arange(i0, i1) - i0) / max(1, i1 - i0)
        sig[i0:i1] += a * np.sin(PI * u) * np.sin(2 * PI * f * (np.arange(i0, i1) / SR))
    return sig
S5SIG = s5_data()
RATIO = [.35, .4, .3, .5, .45, .6, .55, .7, .9, 1.35, 1.6, 1.9, 2.2, 2.5]


def s5(ctx, t, dur):
    if t < 3.7: cap = "1  Learn what a healthy bit feels like"
    elif t < 8.5: cap = "2  Compare every hole with it"
    else: cap = "3  Catch sudden breakage"
    chrome(ctx, t, dur, 3, cap, 0.0, "Illustrative simulated signals")
    panel(ctx, 50, 100, 830, 560)
    text(ctx, "Vibration (live)", 74, 138, 22, C["dim"])
    # waveform
    wx, wy, ww, wh = 74, 160, 780, 160
    win = 2.6; n = 390
    pts = []
    for k in range(n):
        tau = t - win + k / n * win; i = int(tau * SR)
        v = S5SIG[i] if 0 <= i < len(S5SIG) else 0
        pts.append((wx + k / n * ww, wy + wh / 2 - clamp(v / 2.6, -1, 1) * wh / 2))
    line(ctx, [(wx, wy + wh / 2), (wx + ww, wy + wh / 2)], C["line"], 1)
    line(ctx, pts, C["blue"], 2)
    # lower area
    by = 360
    learned = int(clamp((t - .3) / .11, 0, 30))
    if t < 4.0:
        text(ctx, f"Learning the healthy range:  {learned} of 30 holes", 74, by + 10, 26, C["text"], True)
        for i in range(30):
            circle(ctx, 90 + i * 25.5, by + 70, 9, C["green"] if i < learned else C["line"])
        text(ctx, "It remembers how a healthy bit vibrates. Nothing is assumed in advance.", 74, by + 140, 22, C["dim"])
        ctx.rectangle(74, by + 180, 780, 90); col(ctx, (.15, .15, .17)); ctx.fill()
        text(ctx, "Strength, sharp spikes, frequency bands, spindle tone ...", 90, by + 232, 22, C["dim"])
    else:
        text(ctx, "Difference from healthy, each hole", 74, by + 8, 22, C["dim"])
        gx, gy, gw, gh = 90, by + 30, 760, 230
        ymax = 2.7; Y = lambda r: gy + gh - r / ymax * gh
        line(ctx, [(gx, Y(1.0)), (gx + gw, Y(1.0))], C["amber"], 2, 1, [8, 6])
        text(ctx, "limit", gx, Y(1.0) - 8, 20, C["amber"], False, "l")
        for j, r in enumerate(RATIO):
            tj = 4.0 + j * .28 + .16
            g = ease(seg(t, tj, tj + .25))
            if g <= 0: continue
            c = C["green"] if r < 1 else (C["amber"] if j in (9,) else C["red"])
            rrect(ctx, gx + j * 54, Y(r * g), 38, gh - (Y(r * g) - gy), 5); col(ctx, c); ctx.fill()
    # verdict card
    panel(ctx, 910, 100, 320, 560)
    if t < 3.9: v, c, sub = "LEARNING", C["blue"], f"{learned} / 30 holes"
    elif t < 6.68: v, c, sub = "NORMAL", C["green"], "Within healthy range"
    elif t < 6.96: v, c, sub = "WATCH", C["amber"], "One hole beyond the limit"
    elif t < 8.5: v, c, sub = "DAMAGE", C["red"], "2 of last 3 holes over limit"
    else: v, c, sub = "BREAK", C["red"], "Sudden jump, then no more holes"
    fl = 1.0 if t < 8.5 else .75 + .25 * math.sin(t * 14)
    glow(ctx, 1070, 300, 150, c, .35 * fl)
    word(ctx, v, 1070, 320, 58 if len(v) < 8 else 46, c, fl)
    text(ctx, sub, 1070, 366, 20, C["dim"], False, "c")
    rules = [("One odd hole", "watch"), ("2 of 3 holes", "damage"), ("Jump over 3x", "break"), ("No hole seen", "break")]
    for i, (a_, b_) in enumerate(rules):
        text(ctx, a_, 940, 470 + i * 42, 21, C["text"]); text(ctx, b_, 1204, 470 + i * 42, 21, C["red"] if b_ != "watch" else C["amber"], True, "r")
    if t >= 9.8:
        a = ease(seg(t, 9.8, 10.3)); text(ctx, "NO HOLE SEEN for a long time: check the bit", 465, 600, 28, C["red"], True, "c", a)


def s6(ctx, t, dur):
    chrome(ctx, t, dur, 4, "Current, sound, temperature and the camera confirm or question the vibration result.", 0.3, "Illustrative simulated signals")
    cards = [(60, 120, "Motor current", C["amber"], "HIGH LOAD", C["red"], .4),
             (660, 120, "Sound", C["purple"], "CHIRPING", C["red"], 1.5),
             (60, 380, "Temperature", C["accent"], "RISING", C["amber"], 2.6),
             (660, 380, "Camera: bit outline", C["green"], "CHIP: BAD", C["red"], 3.7)]
    for x, y, name, c, verdict, vc, t0 in cards:
        a = ease(seg(t, t0, t0 + .5)); u = seg(t, t0 + .2, t0 + 2.2)
        panel(ctx, x, y, 560, 240, a=a); text(ctx, name, x + 24, y + 40, 24, C["dim"], False, "l", a)
        cx0, cy0, cw, ch = x + 24, y + 62, 330, 150
        if name == "Motor current":
            pts = [(cx0 + k * cw / 120, cy0 + ch - 20 - (14 + 70 * (k / 120) ** 1.4) * (.5 + .5 * math.sin(k * .8 + 1.0) ** 2)) for k in range(int(121 * u))]
        elif name == "Sound":
            pts = []
            for k in range(int(240 * u)):
                f = 14 if k < 120 else 38; amp = 24 if k < 120 else 52
                pts.append((cx0 + k * cw / 240, cy0 + ch / 2 + amp * math.sin(k * f / 30) * (1 if k < 120 else 1 + .2 * math.sin(k))))
        elif name == "Temperature":
            pts = [(cx0 + k * cw / 120, cy0 + ch - 24 - 90 * (k / 120) ** 1.2 + 3 * math.sin(k)) for k in range(int(121 * u))]
        else:
            pts = []
        if pts and len(pts) > 1: line(ctx, pts, c, 3, a)
        if name.startswith("Camera"):
            ox, oy = cx0 + 160, cy0 + 4
            half = 20; pa = []
            outline = lambda chip: [(ox - half, oy + ch - 14), (ox - half, oy + 36 + (30 if chip else 0)), (ox - (6 if chip else 0), oy) if not chip else (ox - 2, oy + 30), (ox + half, oy + 36), (ox + half, oy + ch - 14)]
            line(ctx, outline(False) + [(ox - half, oy + ch - 14)], C["dim"], 2, a * .7, [6, 5])
            line(ctx, outline(True), c if u < .6 else C["red"], 3.5, a)
            if u > .6: circle(ctx, ox + 12, oy + 38, 15, C["red"], a * ease(seg(u, .6, .9)), False, 3)
            text(ctx, "dashed = good bit", cx0, y + 228, 18, C["dim"], False, "l", a)
        va = ease(seg(t, t0 + 1.8, t0 + 2.3))
        word(ctx, verdict, x + 450, y + 150, 30 if len(verdict) < 9 else 26, vc, va)
    text(ctx, "Vibration decides. These add evidence and reduce false alarms.", 640, 654, 20, C["accent"], True, "c", ease(seg(t, 5.6, 6.2)))


def gauge(ctx, cx, cy, r, frac, c, label):
    a0, a1 = .75 * PI, 2.25 * PI
    ctx.set_line_width(20); ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    col(ctx, C["line"]); ctx.new_sub_path(); ctx.arc(cx, cy, r, a0, a1); ctx.stroke()
    if frac > .01:
        col(ctx, c); ctx.new_sub_path(); ctx.arc(cx, cy, r, a0, a0 + (a1 - a0) * frac); ctx.stroke()
    ctx.set_line_cap(cairo.LINE_CAP_BUTT)
    word(ctx, label, cx, cy + 22, 64, c)


def s7(ctx, t, dur):
    chrome(ctx, t, dur, 5, "One screen: verdict, bit health, life left, stress and the affected holes.", 0.3, "Illustrative simulated demo data")
    if t < 3: health = lerp(96, 82, t / 3); st = ("HEALTHY", C["green"], "Keep drilling.", (.17, .5, .34))
    elif t < 5.5: health = lerp(82, 58, (t - 3) / 2.5); st = ("WATCH", C["amber"], "Watch the next holes.", (.62, .44, .16))
    elif t < 8.0: health = lerp(58, 40, (t - 5.5) / 2.5); st = ("CHECK BIT", C["red"], "Stop and inspect the bit.", (.76, .33, .25))
    elif t < 8.6: health = 40; st = ("CHECK BIT", C["red"], "Operator checks the bit ...", (.76, .33, .25))
    else:
        health = lerp(40, 100, ease(seg(t, 8.6, 9.2))); st = ("HEALTHY", C["green"], "New bit fitted. Tracking restarts.", (.17, .5, .34))
    stress = lerp(10, 30, seg(t, 0, 3)) if t < 3 else (lerp(30, 55, seg(t, 3, 5.5)) if t < 5.5 else (lerp(55, 72, seg(t, 5.5, 8)) if t < 8.6 else lerp(72, 0, ease(seg(t, 8.6, 9.2)))))
    # status card
    rrect(ctx, 50, 100, 520, 200, 20); col(ctx, st[3]); ctx.fill()
    word(ctx, st[0], 90, 195, 78, C["text"], 1, "l"); text(ctx, st[2], 90, 245, 26, C["text"], False, "l", .9)
    if 5.5 <= t < 8.6: text(ctx, "Check holes #35 to #38", 90, 280, 22, C["text"], True, "l", ease(seg(t, 5.8, 6.3)))
    if 8.0 <= t < 9.0:
        pr = 1 if 8.3 < t < 8.6 else 0
        rrect(ctx, 380, 232, 170, 44, 10); col(ctx, C["card"] if not pr else C["accent"]); ctx.fill()
        text(ctx, "Checked / replaced", 465, 261, 18, C["text"], True, "c")
    # small cards
    lives = "~140" if t < 3 else ("~60" if t < 5.5 else ("REPLACE" if t < 8.6 else "~300"))
    faults = 0 if t < 5.5 else (1 if t < 6.3 else (3 if t < 8.6 else 0))
    for i, (lab, val, c) in enumerate([("Life left", lives, C["text"]), ("Job", "DRILLING", C["green"]), ("Faulty holes", str(faults), C["red"] if faults else C["green"])]):
        x = 50 + i * 175
        panel(ctx, x, 320, 165, 120); text(ctx, lab, x + 16, 354, 18, C["dim"]); word(ctx, val, x + 16, 412, 34 if len(val) < 6 else 25, c, 1, "l")
    # gauge + stress
    panel(ctx, 600, 100, 300, 340); text(ctx, "Bit health", 622, 138, 20, C["dim"])
    hc = C["green"] if health > 70 else (C["amber"] if health > 45 else C["red"])
    gauge(ctx, 750, 285, 95, health / 100, hc, f"{int(health)}%")
    panel(ctx, 930, 100, 300, 160); text(ctx, "Stress built up", 952, 138, 20, C["dim"])
    sc = C["green"] if stress < 40 else (C["amber"] if stress < 70 else C["red"])
    word(ctx, f"{int(stress)}%", 952, 205, 56, sc, 1, "l")
    rrect(ctx, 952, 225, 256, 12, 6); col(ctx, C["line"]); ctx.fill(); rrect(ctx, 952, 225, 256 * stress / 100, 12, 6); col(ctx, sc); ctx.fill()
    panel(ctx, 930, 280, 300, 160); text(ctx, "Signals", 952, 318, 20, C["dim"])
    words = [("Vibration", "NORMAL" if t < 5.5 else "ABNORMAL"), ("Sound", "NORMAL" if t < 5.0 else "CHIRPING"), ("Current", "NORMAL" if t < 4.5 else "HIGH LOAD"), ("Temp", "STEADY" if t < 4 else "RISING")]
    if t >= 8.6: words = [(a_, "NORMAL" if a_ != "Temp" else "STEADY") for a_, _ in words]
    for i, (a_, b_) in enumerate(words):
        text(ctx, a_, 952, 350 + i * 22, 17, C["dim"]); text(ctx, b_, 1208, 350 + i * 22, 17, C["green"] if b_ in ("NORMAL", "STEADY") else C["red"] if b_ != "RISING" else C["amber"], True, "r")
    # wear per hole bars
    panel(ctx, 50, 460, 1180, 190); text(ctx, "Wear per hole  (dashed line = limit)", 74, 492, 20, C["dim"])
    nb = 40; gx, gy, gw, gh = 80, 504, 1120, 128
    line(ctx, [(gx, gy + gh * .45), (gx + gw, gy + gh * .45)], C["amber"], 2, 1, [8, 6])
    shown = int(clamp(t / 8.0, 0, 1) * nb) if t < 8.6 else 0
    for k in range(shown):
        r = .25 + .1 * math.sin(k * 2.3) + (0 if k < 18 else (k - 17) * .055)
        r = clamp(r, .08, 1.0); c = C["green"] if r < .45 else (C["amber"] if r < .62 else C["red"])
        rrect(ctx, gx + k * 28, gy + gh - r * gh, 20, r * gh, 4); col(ctx, c); ctx.fill()


def s8(ctx, t, dur):
    text(ctx, "DRILL", 640 - 130, 210, 90, C["text"], True, "c", ease(seg(t, .2, .9)))
    text(ctx, "TWIN", 640 + 130, 210, 90, C["accent"], True, "c", ease(seg(t, .2, .9)))
    items = [("Vibration decides", "Learns each bit's healthy signature, so it adapts to any bit size and machine."),
             ("Other sensors cross-check", "Current, sound, temperature and camera reduce false alarms."),
             ("The operator is told which holes to check", "Alerts before more defective boards are produced.")]
    for i, (a_, b_) in enumerate(items):
        a = ease(seg(t, 1.0 + i * .7, 1.5 + i * .7))
        circle(ctx, 190, 320 + i * 90, 9, C["accent"], a); text(ctx, a_, 220, 330 + i * 90, 32, C["text"], True, "l", a)
        text(ctx, b_, 220, 362 + i * 90, 22, C["dim"], False, "l", a)
    a = ease(seg(t, 3.4, 4.0))
    panel(ctx, 190, 590, 900, 80, a=a, stroke=C["amber"])
    text(ctx, "Demo signals are simulated and the limits are assumptions.", 640, 623, 22, C["amber"], True, "c", a)
    text(ctx, "Calibrate on real worn and broken bits before relying on it.", 640, 652, 20, C["dim"], False, "c", a)


SCENES = {"s1": (4.0, s1), "s2": (6.8, s2), "s3": (8.0, s3), "s4": (6.0, s4), "s5": (11.0, s5), "s6": (7.0, s6), "s7": (9.5, s7), "s8": (5.0, s8)}


def draw_frame(ctx, fn, t, dur):
    ctx.set_source_rgb(*C["bg"]); ctx.paint()
    fn(ctx, t, dur)
    f = max(1 - t / .3, 1 - (dur - t) / .3, 0)
    if f > 0: ctx.set_source_rgba(*C["bg"], clamp(f)); ctx.paint()


def render(name):
    dur, fn = SCENES[name]; n = int(dur * FPS)
    tmp, final = f"/tmp/vid/{name}.tmp.mp4", f"/tmp/vid/{name}.mp4"
    p = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "bgr0", "-s", f"{W}x{H}", "-r", str(FPS),
                          "-i", "-", "-c:v", "libx264", "-crf", "20", "-preset", "veryfast", "-pix_fmt", "yuv420p", tmp], stdin=subprocess.PIPE)
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H); ctx = cairo.Context(surf)
    for i in range(n):
        draw_frame(ctx, fn, i / FPS, dur); surf.flush(); p.stdin.write(bytes(surf.get_data()))
    p.stdin.close()
    if p.wait() == 0: os.rename(tmp, final)
    else: raise SystemExit("ffmpeg failed")


if __name__ == "__main__":
    if sys.argv[1] == "still":
        dur, fn = SCENES[sys.argv[2]]
        surf = cairo.ImageSurface(cairo.FORMAT_RGB24, W, H); ctx = cairo.Context(surf)
        draw_frame(ctx, fn, float(sys.argv[3]), dur); surf.write_to_png(sys.argv[4])
    else:
        render(sys.argv[1])
