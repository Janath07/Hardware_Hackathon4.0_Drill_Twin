"""
Drill Twin: desktop window (no web page, no browser, no local web server).

    python hub_gui.py            real sensor box and camera
    python hub_gui.py --demo     simulated sensor box and camera (to look around)

Why this is faster than the web page: the camera picture goes from the program's memory straight onto the
window. The web page had to compress each picture to JPEG, send it through a local web server, wait for the
browser to ask for it and decode it again.

It uses the same engine as hub.py (same model, same camera check, same hello to the Glyph and the camera),
so only one of hub.py / hub_gui.py may run at a time. tkinter comes with Python on Windows: nothing new to install.
"""
import sys
from collections import deque
import threading
import time
import tkinter as tk

import hub                      # the engine; this also checks that all the files are in this folder
import cv2
import numpy as np

# ----------------------------------------------------------------------------- colours (same as the black web page)
BG, CARD, INK, MUTE, LINE = "#000000", "#0d1117", "#e8edf3", "#98a4b3", "#27303b"
STATE = {  # state -> (card background, border/accent, text)
    "HEALTHY":  ("#06260f", "#4ade80", "#86efac"),
    "WEAR":     ("#2b2203", "#facc15", "#fde68a"),
    "WORN":     ("#2d1604", "#fb923c", "#fdba74"),
    "CHECK BIT": ("#2d1604", "#fb923c", "#fdba74"),
    "BROKEN":   ("#2e0b0b", "#f87171", "#fca5a5"),
    "LEARNING": ("#08203d", "#60a5fa", "#93c5fd"),
    "NO DATA":  ("#161b22", "#9aa5b3", "#cbd5e1"),
}
NAMES = dict(V="Vibration", C="Current", M="Sound", T="Temperature")
SAFETY = ("SAFETY   This screen only advises. It does not stop the machine. If it says BROKEN, or you see, hear or smell anything wrong, "
          "stop the machine yourself.  Wear eye protection: a tiny carbide bit can snap and throw sharp pieces.  Wait until the spindle has stopped "
          "before you touch the bit, the board or the sensors.  The sensor box is USB low voltage only: never connect mains to it.  "
          "This is an early version tuned on simulated data: always look at the bit yourself before you decide.")
GRAPH_SECONDS = 120                      # how much history the four sensor graphs show
CAM_W, CAM_H = 440, 330
FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI", 10, "bold")


def fmt(v, d=2):
    return "–" if v is None else f"{v:.{d}f}"


def health_score(s):
    """Bit health out of 100, or None while the monitor is still learning.
    It is read off the wear score: 0 -> 100, notice line -> 60, change line -> 20, twice the change line -> 0.
    A broken bit is 0, and a bad camera look takes 10 off. These numbers are assumptions, tuned on simulated data only."""
    if s["state"] == "BROKEN":
        return 0
    wear = [w for w in s["wear"] if w is not None]
    if not s["has_base"] or not wear:
        return None
    w = max(wear[-1], 0.0)
    h = float(np.interp(w, [0, s["wear_at"], s["worn_at"], 2 * s["worn_at"]], [100, 60, 20, 0]))
    res = s["vision"]["last"]
    if res and res["result"] == "BAD":
        h -= 10
    if s["state"] == "CHECK BIT":
        h = min(h, 50)
    if s["state"] == "HEALTHY":                  # the score never contradicts the verdict word
        h = max(h, 61)
    elif s["state"] == "WEAR":
        h = min(max(h, 21), 59)
    elif s["state"] == "WORN":
        h = min(h, 20)
    return int(round(max(0.0, min(100.0, h))))


def health_words(h):
    if h is None:
        return "learning"
    if h == 0:
        return "bit broken"
    if h >= 80:
        return "good"
    if h >= 60:
        return "fair, keep watching"
    if h >= 20:
        return "wearing, plan a change"
    return "change the bit now"


def camera_frame():
    """Newest camera picture as a BGR array (with the outline box in outline mode), or None."""
    with hub.LOCK:
        frame = None if hub.CAM["frame"] is None else hub.CAM["frame"].copy()
        seen = hub.CAM["seen"]
    if frame is None:
        return None, seen
    if hub.VIS is not None and hub.VIS.mode == "outline":
        try:
            import bit_check
            x0, y0, x1, y1 = bit_check.box_of(frame)
            cv2.rectangle(frame, (x0, y0), (x1, y1), (0, 200, 0), 1)
        except Exception:
            pass
    return frame, seen


def to_photo(frame):
    """BGR array -> tkinter picture, fitted into CAM_W x CAM_H. Uses the PPM format so no extra package is needed."""
    h, w = frame.shape[:2]
    k = min(CAM_W / w, CAM_H / h)
    small = cv2.resize(frame, (max(1, int(w * k)), max(1, int(h * k))), interpolation=cv2.INTER_LINEAR)
    rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
    head = f"P6 {rgb.shape[1]} {rgb.shape[0]} 255\n".encode()
    return tk.PhotoImage(data=head + rgb.tobytes(), format="PPM")


class App:
    def __init__(self, root):
        self.root = root
        self.s = None
        self.cam_seen = 0.0
        self.photo = None
        self.armed = {}                              # button name -> time it was armed (two-click confirm)
        self.toast_until = 0.0
        self.chart_key = None
        self.hist = deque(maxlen=int(GRAPH_SECONDS / 0.15) + 50)   # (time, amps, vib, snd, temp) every refresh
        self.last_graph = 0.0
        root.title("Drill Twin · drill bit monitor")
        root.configure(bg=BG)
        root.geometry(f"1280x{min(930, max(600, root.winfo_screenheight() - 90))}")
        root.minsize(1000, 700)
        self.build()
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.tick_state()
        self.tick_camera()

    # ------------------------------------------------------------------------- layout
    def card(self, parent, title=None, **kw):
        f = tk.Frame(parent, bg=CARD, highlightbackground=LINE, highlightthickness=1, **kw)
        if title:
            tk.Label(f, text=title.upper(), bg=CARD, fg=MUTE, font=("Segoe UI", 9, "bold")).pack(anchor="w", padx=12, pady=(8, 2))
        return f

    def build(self):
        # The whole page sits in a scrollable area, so it also works on a small laptop screen.
        outer = tk.Canvas(self.root, bg=BG, highlightthickness=0)
        bar = tk.Scrollbar(self.root, orient="vertical", command=outer.yview)
        outer.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        outer.pack(side="left", fill="both", expand=True)
        r = tk.Frame(outer, bg=BG)
        win = outer.create_window(0, 0, window=r, anchor="nw")
        r.bind("<Configure>", lambda e: outer.configure(scrollregion=outer.bbox("all")))
        outer.bind("<Configure>", lambda e: outer.itemconfigure(win, width=e.width))
        self.root.bind_all("<MouseWheel>", lambda e: outer.yview_scroll(int(-e.delta / 120), "units"))
        self.root.bind_all("<Button-4>", lambda e: outer.yview_scroll(-3, "units"))
        self.root.bind_all("<Button-5>", lambda e: outer.yview_scroll(3, "units"))
        head = tk.Frame(r, bg="#0a0f16")
        head.pack(fill="x")
        tk.Label(head, text="Drill Twin · drill bit monitor", bg="#0a0f16", fg="white", font=("Segoe UI", 13, "bold")).pack(side="left", padx=16, pady=9)
        self.pills = {}
        for k in ("Camera", "T", "M", "C", "V"):
            lab = tk.Label(head, text="●  " + NAMES.get(k, k), bg="#161b22", fg=MUTE, font=("Segoe UI", 9), padx=8, pady=2)
            lab.pack(side="right", padx=4)
            self.pills[k] = lab

        body = tk.Frame(r, bg=BG)
        body.pack(fill="x", padx=12, pady=(8, 4))
        bottom = tk.Frame(r, bg=BG)
        bottom.pack(fill="x", padx=12, pady=(0, 8))
        body.columnconfigure(0, weight=3, uniform="c")
        body.columnconfigure(1, weight=2, uniform="c")

        # verdict
        self.verdict = tk.Frame(body, highlightthickness=2)
        self.verdict.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.vword = tk.Label(self.verdict, font=("Segoe UI", 28, "bold"))
        self.vword.grid(row=0, column=0, padx=(16, 20), pady=(8, 0), sticky="w")
        self.vsent = tk.Label(self.verdict, font=("Segoe UI", 13), wraplength=700, justify="left")
        self.vsent.grid(row=0, column=1, sticky="w", pady=(8, 0))
        self.hbox = tk.Frame(self.verdict)
        self.hbox.grid(row=0, column=2, rowspan=2, padx=16, pady=6, sticky="e")
        self.hcap = tk.Label(self.hbox, text="BIT HEALTH", font=("Segoe UI", 8, "bold"))
        self.hcap.pack(anchor="e")
        self.hnum = tk.Label(self.hbox, text="–", font=("Segoe UI", 30, "bold"))
        self.hnum.pack(anchor="e")
        self.hbar = tk.Canvas(self.hbox, width=150, height=8, highlightthickness=0)
        self.hbar.pack(anchor="e", pady=(0, 2))
        self.hword = tk.Label(self.hbox, text="", font=("Segoe UI", 9))
        self.hword.pack(anchor="e")
        self.vsub = tk.Label(self.verdict, font=("Segoe UI", 9))
        self.vsub.grid(row=1, column=0, columnspan=2, sticky="w", padx=16, pady=(0, 8))
        self.verdict.columnconfigure(1, weight=1)

        # learning steps
        self.steps_f = tk.Frame(body, bg=BG)
        self.steps_f.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.steps = []
        titles = [("1. Machine OFF", "Room quiet. 3 seconds."), ("2. Machine ON", "Do not drill yet. 5 seconds."),
                  ("3. Keep it running", "Not drilling. 3 seconds."), ("4. Drill good holes", "With a good, new bit.")]
        for i, (a, b) in enumerate(titles):
            f = tk.Frame(self.steps_f, bg=CARD, highlightbackground=LINE, highlightthickness=1)
            f.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0))
            self.steps_f.columnconfigure(i, weight=1, uniform="s")
            la = tk.Label(f, text=a, bg=CARD, fg=INK, font=FONT_B, anchor="w")
            lb = tk.Label(f, text=b, bg=CARD, fg=MUTE, font=FONT, anchor="w")
            la.pack(fill="x", padx=10, pady=(6, 0)); lb.pack(fill="x", padx=10, pady=(0, 6))
            self.steps.append((f, la, lb))

        # tiles
        tiles = tk.Frame(body, bg=BG)
        tiles.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 8))
        self.tiles = {}
        for i, (key, title, unit) in enumerate([("cur", "Motor current", "A"), ("vib", "Vibration", "g"), ("snd", "Sound", "level"), ("tmp", "Temperature", "°C")]):
            c = self.card(tiles, title)
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            tiles.columnconfigure(i, weight=1, uniform="t")
            big = tk.Label(c, text="–", bg=CARD, fg=INK, font=("Segoe UI", 24, "bold"), anchor="w")
            big.pack(fill="x", padx=12)
            note = tk.Label(c, text="", bg=CARD, fg=MUTE, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=250)
            note.pack(fill="x", padx=12)
            flag = tk.Label(c, text="", bg=CARD, font=("Segoe UI", 9, "bold"), anchor="w")
            flag.pack(fill="x", padx=12)
            graph = tk.Canvas(c, height=108, bg=CARD, highlightthickness=0)
            graph.pack(fill="x", padx=8, pady=(0, 8))
            self.tiles[key] = (big, note, flag, unit, graph)

        # left column: chart + cycles + events
        left = tk.Frame(body, bg=BG)
        left.grid(row=3, column=0, sticky="nsew", padx=(0, 8))
        left.columnconfigure(0, weight=1)
        cc = self.card(left, "Bit wear over the drilling cycles")
        cc.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.chart = tk.Canvas(cc, height=150, bg=CARD, highlightthickness=0)
        self.chart.pack(fill="x", padx=10)
        self.chart.bind("<Configure>", lambda e: self.draw_chart(force=True))
        self.chartnote = tk.Label(cc, text="", bg=CARD, fg=MUTE, font=("Segoe UI", 9), anchor="w")
        self.chartnote.pack(fill="x", padx=12, pady=(0, 6))
        cy = self.card(left, "Latest cycles")
        cy.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self.cycles = tk.Label(cy, text="", bg=CARD, fg=INK, font=("Consolas", 9), anchor="w", justify="left")
        self.cycles.pack(fill="x", padx=12, pady=(0, 8))
        lower = tk.Frame(body, bg=BG)
        lower.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        lower.columnconfigure(0, weight=3, uniform="l"); lower.columnconfigure(1, weight=2, uniform="l")
        ev = self.card(lower, "Events")
        ev.grid(row=0, column=0, sticky="nsew", padx=(0, 8))
        self.events = tk.Label(ev, text="", bg=CARD, fg=INK, font=("Segoe UI", 9), anchor="nw", justify="left", wraplength=640, height=8)
        self.events.pack(fill="x", padx=12, pady=(0, 8))

        # right column: camera + messages
        right = tk.Frame(body, bg=BG)
        right.grid(row=3, column=1, sticky="nsew")
        right.columnconfigure(0, weight=1)
        cam = self.card(right, "Camera check")
        cam.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.cam_label = tk.Label(cam, bg="#000000", fg=MUTE, text="No camera picture yet.", width=1, height=1)
        self.cam_label.pack(padx=10, pady=(0, 6))
        self.cam_label.configure(width=CAM_W // 8, height=CAM_H // 16)
        row = tk.Frame(cam, bg=CARD)
        row.pack(fill="x", padx=10)
        self.chip = tk.Label(row, text="NOT CHECKED", font=("Segoe UI", 9, "bold"), padx=8)
        self.chip.pack(side="left")
        self.vdetail = tk.Label(row, text="", bg=CARD, fg=INK, font=("Segoe UI", 9), anchor="w", wraplength=380, justify="left")
        self.vdetail.pack(side="left", padx=8)
        self.vnote = tk.Label(cam, text="", bg=CARD, fg=MUTE, font=("Segoe UI", 9), anchor="w", justify="left", wraplength=500)
        self.vnote.pack(fill="x", padx=12, pady=(4, 2))
        btns = tk.Frame(cam, bg=CARD)
        btns.pack(fill="x", padx=10, pady=(2, 10))
        self.b_check = self.button(btns, "Check bit now", lambda: self.act("check_now"))
        self.b_save = self.button(btns, "Save good photo", lambda: self.act("save_good"))
        self.b_save.pack_forget()
        msg = self.card(lower, "What the monitor says")
        msg.grid(row=0, column=1, sticky="nsew")
        self.msgs = tk.Label(msg, text="", bg=CARD, fg=INK, font=("Segoe UI", 9), anchor="nw", justify="left", wraplength=470, height=8)
        self.msgs.pack(fill="x", padx=12, pady=(0, 8))

        # controls + safety + toast
        ctl = tk.Frame(bottom, bg=BG)
        ctl.pack(fill="x")
        self.b_new = self.button(ctl, "New bit", lambda: self.confirm("new_bit", self.b_new, "New bit"))
        self.b_relearn = self.button(ctl, "Learn everything again", lambda: self.confirm("relearn", self.b_relearn, "Learn everything again"))
        self.toast = tk.Label(ctl, text="", bg=BG, fg="#93c5fd", font=FONT_B)
        self.toast.pack(side="left", padx=14)
        tk.Label(ctl, text="New bit: after you change the drill bit, then drill 8 good holes.   Learn everything again: if the machine, motor speed or sensor positions changed.",
                 bg=BG, fg=MUTE, font=("Segoe UI", 8)).pack(side="right")
        tk.Label(bottom, text=SAFETY, bg="#140808", fg="#fca5a5", font=("Segoe UI", 9), wraplength=1230, justify="left",
                 highlightbackground="#7f1d1d", highlightthickness=1, padx=10, pady=6).pack(fill="x", pady=(8, 0))

    def button(self, parent, text, cmd, side="left"):
        b = tk.Button(parent, text=text, command=cmd, bg="#141a22", fg=INK, activebackground="#1e2733", activeforeground=INK,
                      relief="flat", bd=0, padx=14, pady=6, font=FONT, highlightbackground="#3a4553", highlightthickness=1, cursor="hand2")
        b.pack(side=side, padx=(0, 8))
        return b

    # ------------------------------------------------------------------------- actions
    def confirm(self, name, btn, label):
        """Two clicks within 4 seconds, so a stray click cannot throw the learning away."""
        now = time.time()
        if now - self.armed.get(name, 0) < 4.0:
            self.armed.pop(name, None)
            btn.configure(text=label, bg="#141a22")
            self.act(name)
        else:
            self.armed[name] = now
            btn.configure(text="Click again to confirm", bg="#7f1d1d")

    def act(self, name):
        def work():
            try:
                ok, msg = hub.do_action(name)
            except Exception as e:                   # never let a button crash the window
                ok, msg = False, f"Could not do that: {e}"
            self.root.after(0, lambda: self.say(msg))
        threading.Thread(target=work, daemon=True).start()

    def say(self, text):
        self.toast.configure(text=text)
        self.toast_until = time.time() + 5.0

    # ------------------------------------------------------------------------- refresh
    def tick_state(self):
        try:
            self.render(hub.snapshot())
        except Exception as e:
            self.say(f"Display error: {e}")
        for name, btn, label in (("new_bit", self.b_new, "New bit"), ("relearn", self.b_relearn, "Learn everything again")):
            if name in self.armed and time.time() - self.armed[name] > 4.0:
                self.armed.pop(name); btn.configure(text=label, bg="#141a22")
        if self.toast_until and time.time() > self.toast_until:
            self.toast.configure(text=""); self.toast_until = 0.0
        self.root.after(150, self.tick_state)

    def tick_camera(self):
        """Fast loop: show each new picture the moment it arrives. Nothing is compressed or sent anywhere."""
        try:
            frame, seen = camera_frame()
            if frame is not None and seen != self.cam_seen:
                self.cam_seen = seen
                self.photo = to_photo(frame)
                self.cam_label.configure(image=self.photo, width=self.photo.width(), height=self.photo.height(), text="")
            elif frame is None or time.time() - seen > 3.0:
                if self.photo is not None or self.cam_label.cget("text") == "":
                    self.photo = None
                    self.cam_label.configure(image="", text="No camera picture.", width=CAM_W // 8, height=CAM_H // 16)
        except Exception as e:
            self.say(f"Camera display error: {e}")
        self.root.after(25, self.tick_camera)

    def render(self, s):
        self.s = s
        for k in "VCMT":
            self.pill(k, s["online"][k])
        self.pill("Camera", s["camera"]["online"])

        bg, edge, fg = STATE.get(s["state"], STATE["NO DATA"])
        self.verdict.configure(bg=bg, highlightbackground=edge, highlightcolor=edge)
        for w in (self.vword, self.vsent, self.vsub):
            w.configure(bg=bg, fg=fg)
        self.vword.configure(text=s["state"])
        self.vsent.configure(text=s["sentence"])
        sub = ("Drilling now · " if s["in_cut"] else "") + f"cycle {s['cycles']} · sensor model says {s['model_state']}"
        if s["camera"]["error"]:
            sub += " · " + s["camera"]["error"]
        self.vsub.configure(text=sub)

        learning = (s["state"] == "LEARNING" or s["phase"] != "run") and s["state"] != "NO DATA"
        if learning:
            self.steps_f.grid()
        else:
            self.steps_f.grid_remove()
        cur = ["zero", "wait", "idle", "run"].index(s["phase"]) if s["phase"] in ("zero", "wait", "idle", "run") else -1
        for i, (f, la, lb) in enumerate(self.steps):
            now, done = i == cur, i < cur
            f.configure(bg="#08203d" if now else CARD, highlightbackground="#60a5fa" if now else LINE)
            la.configure(bg="#08203d" if now else CARD, fg="#555f6b" if done else INK)
            lb.configure(bg="#08203d" if now else CARD, fg="#93c5fd" if now else MUTE)
        if s["phase"] == "run" and s["state"] == "LEARNING":
            self.steps[3][1].configure(text=f"4. Drill good holes ({s['cycles']} of {s['baseline_cycles']})")

        L = s["live"]
        self.tile("cur", L["amps"], 2, L["amps"] is not None,
                  ("Measuring the zero point…" if s["online"]["C"] else "No current data.") if L["amps"] is None else
                  (f"Idle {fmt(s['idle']['amps'])} A · drilling starts above {fmt(s['idle']['limit'])} A" if s["idle"]["limit"] else "Learning the idle current…"),
                  "DRILLING" if s["in_cut"] else "", "#60a5fa")
        self.tile("vib", L["vib"], 2, L["vib"] is not None,
                  ("Measuring…" if s["online"]["V"] else "No vibration data.") if L["vib"] is None else
                  (f"Idle {fmt(s['idle']['vib'])} g" if s["idle"]["vib"] else "Learning the idle vibration…"), "", "#60a5fa")
        self.tile("snd", L["snd"], 0, L["snd"] is not None,
                  ("Measuring…" if s["online"]["M"] else "No sound data.") if L["snd"] is None else
                  ("" if L["snd_peak"] is None else f"Loudest in the last 3 s: {fmt(L['snd_peak'], 0)}"),
                  "LOUD SOUND" if L["loud"] else "", "#fb923c")
        self.tile("tmp", L["temp"], 1, L["temp"] is not None,
                  "No temperature data." if L["temp"] is None else
                  ("" if L["temp_rise"] is None else f"Change since start: {'+' if L['temp_rise'] >= 0 else ''}{fmt(L['temp_rise'], 1)} °C"), "", "#60a5fa")

        self.hist.append((time.time(), L["amps"], L["vib"], L["snd"], L["temp"]))
        if time.time() - self.last_graph > 0.3:
            self.last_graph = time.time()
            self.draw_sparks(s)
        h = health_score(s)
        hcol = edge if h is None else ("#4ade80" if h >= 80 else "#facc15" if h >= 60 else "#fb923c" if h >= 20 else "#f87171")
        for w in (self.hbox, self.hcap, self.hnum, self.hword):
            w.configure(bg=bg)
        self.hbar.configure(bg=bg)
        self.hcap.configure(fg=fg)
        self.hnum.configure(text="–" if h is None else f"{h}", fg=hcol if h is not None else fg)
        self.hword.configure(text="learning…" if h is None else f"out of 100 · {health_words(h)}", fg=fg)
        self.hbar.delete("all")
        self.hbar.create_rectangle(0, 0, 150, 8, fill="#1b222b", outline="")
        if h is not None:
            self.hbar.create_rectangle(0, 0, 150 * h / 100, 8, fill=hcol, outline="")
        self.draw_chart(s=s)
        n = len(s["wear"])
        self.chartnote.configure(text=f"The wear curve appears after the first {s['baseline_cycles']} learning cycles." if n < 2 else
                                 (f"Rough guess: about {s['life']} more cycles before the bit counts as worn." if s["life"] else
                                  "Higher means more worn. Notice at the amber line, change the bit at the red line."))
        lines = [f"{'Cycle':<7}{'Length':>8}{'Extra load':>13}{'Vibration':>11}{'Sound':>8}"]
        for r in s["rows"][:6]:
            lines.append(f"{r['n']:<7}{fmt(r['dur'], 1) + ' s':>8}{('–' if r['cur'] is None else ('+' if r['cur'] >= 0 else '') + fmt(r['cur'])) + ' A':>13}"
                         f"{('–' if r['vib'] is None else '×' + fmt(r['vib'], 1)):>11}{('–' if r['snd'] is None else '×' + fmt(r['snd'], 1)):>8}")
        if not s["rows"]:
            lines.append("No drilling cycles yet.")
        self.cycles.configure(text="\n".join(lines))

        vis, res = s["vision"], s["vision"]["last"]
        col = {"GOOD": ("#06260f", "#4ade80"), "BAD": ("#2e0b0b", "#f87171")}.get(res["result"] if res else "", ("#161b22", "#9aa5b3"))
        self.chip.configure(text=res["result"] if res else "NOT CHECKED", bg=col[0], fg=col[1])
        self.vdetail.configure(text=f"{res['detail']} ({res['at']})" if res else "The camera looks at the bit after each cycle.")
        note = (f"Using your model: {vis['note']}" if vis["mode"] == "model" else
                f"{vis['note'] + '. ' if vis['note'] else ''}Outline check: {vis['refs']} of {vis['need']} good photos saved." if vis["mode"] == "outline" else vis["note"])
        c = s["camera"]
        if c["online"]:
            note += f"  ·  live: {'–' if c['fps'] is None else format(c['fps'], '.1f')} pictures/s, newest {'–' if c['age'] is None else format(c['age'], '.1f')} s old"
        self.vnote.configure(text=note)
        if vis["mode"] == "outline":
            self.b_save.configure(text=f"Save good photo ({vis['refs']} of {vis['need']})")
            if not self.b_save.winfo_ismapped():
                self.b_save.pack(side="left", padx=(0, 8))
        elif self.b_save.winfo_ismapped():
            self.b_save.pack_forget()

        self.events.configure(text="\n".join(f"{e['t']}   {e['kind']}   {e['detail']}" for e in s["events"][:7]) or "Nothing yet.")
        self.msgs.configure(text="\n".join(s["messages"][:6]) or "Nothing yet.")

    def pill(self, k, on):
        lab = self.pills[k if k == "Camera" else k]
        lab.configure(fg="#4ade80" if on else MUTE)

    def tile(self, key, value, digits, ok, note, flag, flagcol):
        big, nlab, flab, unit, _ = self.tiles[key]
        big.configure(text=f"{fmt(value, digits)} {unit}" if ok else "–", fg=INK if ok else "#556070")
        nlab.configure(text=note)
        flab.configure(text=flag, fg=flagcol)

    def draw_sparks(self, s):
        """Four small graphs, one under each reading: the last two minutes."""
        now = time.time()
        idle = s["idle"]
        spec = (("cur", 1, "#60a5fa", 2, idle["limit"], "drilling starts"),
                ("vib", 2, "#a78bfa", 2, idle["vib"], "idle"),
                ("snd", 3, "#fb923c", 0, None, ""),
                ("tmp", 4, "#4ade80", 1, None, ""))
        for key, col, color, digits, ref, ref_name in spec:
            c = self.tiles[key][4]
            w, h = c.winfo_width(), c.winfo_height()
            if w < 30:
                continue
            c.delete("all")
            pts = [(t, r[col]) for r in self.hist for t in [r[0]] if now - t <= GRAPH_SECONDS]
            vals = [v for _, v in pts if v is not None]
            padL, padR, padT, padB = 34, 6, 6, 18
            if not vals:
                c.create_text(w / 2, h / 2, text="no data", fill="#556070", font=("Segoe UI", 9))
                continue
            lo, hi = min(vals), max(vals)
            if key in ("cur", "vib", "snd"):
                lo = min(lo, 0.0)
            if ref is not None:
                hi = max(hi, ref)
            span = hi - lo
            if span < (0.2 if key == "tmp" else 1e-6 + 0.05 * max(abs(hi), 1e-3)):
                mid = (hi + lo) / 2
                half = 0.5 if key == "tmp" else max(abs(mid) * 0.1, 0.05)
                lo, hi = mid - half, mid + half
            else:
                lo, hi = lo - span * 0.05 if key == "tmp" else lo, hi + span * 0.08
            Y = lambda v: padT + (h - padT - padB) * (1 - (v - lo) / (hi - lo))
            X = lambda t: padL + (w - padL - padR) * (1 - (now - t) / GRAPH_SECONDS)
            for v in (lo, hi):
                c.create_line(padL, Y(v), w - padR, Y(v), fill=LINE)
                c.create_text(padL - 4, Y(v), text=f"{v:.{digits}f}", fill=MUTE, anchor="e", font=("Segoe UI", 7))
            if ref is not None:
                c.create_line(padL, Y(ref), w - padR, Y(ref), fill="#facc15", dash=(4, 3))
                c.create_text(padL + 3, Y(ref) - 6, text=ref_name, fill="#facc15", anchor="w", font=("Segoe UI", 7))
            run = []
            for t, v in pts + [(now + 1, None)]:
                if v is None:
                    if len(run) >= 2:
                        c.create_line(*run, fill=color, width=1.6)
                    run = []
                else:
                    run += [X(t), Y(v)]
            c.create_text(padL, h - 4, text=f"{GRAPH_SECONDS // 60} min ago", fill=MUTE, anchor="w", font=("Segoe UI", 7))
            c.create_text(w - padR, h - 4, text="now", fill=MUTE, anchor="e", font=("Segoe UI", 7))

    def draw_chart(self, s=None, force=False):
        s = s or self.s
        if s is None:
            return
        c = self.chart
        w, h = c.winfo_width(), c.winfo_height()
        key = (w, h, tuple(s["wear"]), s["wear_first"], s["wear_at"], s["worn_at"])
        if key == self.chart_key and not force:
            return
        self.chart_key = key
        c.delete("all")
        padL, padR, padT, padB = 36, 12, 10, 24
        ymax = max(6.0, max([v for v in s["wear"] if v is not None] or [0]) * 1.1)
        Y = lambda v: padT + (h - padT - padB) * (1 - min(v, ymax) / ymax)
        n = len(s["wear"])
        X = lambda i: padL + (w - padL - padR) * (i / max(n - 1, 1))
        for t in range(0, int(ymax) + 1, 2):
            c.create_line(padL, Y(t), w - padR, Y(t), fill=LINE)
            c.create_text(padL - 6, Y(t), text=str(t), fill=MUTE, anchor="e", font=("Segoe UI", 8))
        for v, col, txt in ((s["wear_at"], "#facc15", "notice"), (s["worn_at"], "#fb923c", "change the bit")):
            c.create_line(padL, Y(v), w - padR, Y(v), fill=col, dash=(5, 4))
            c.create_text(w - padR - 2, Y(v) - 8, text=txt, fill=col, anchor="e", font=("Segoe UI", 8))
        if n < 1:
            c.create_text(w / 2, h / 2, text="waiting for cycles after learning", fill=MUTE, font=("Segoe UI", 9))
            return
        pts = []
        for i, v in enumerate(s["wear"]):
            if v is not None:
                pts += [X(i), Y(v)]
        if len(pts) >= 4:
            c.create_line(*pts, fill="#60a5fa", width=2.5, joinstyle="round")
        if len(pts) >= 2:
            c.create_oval(pts[-2] - 4, pts[-1] - 4, pts[-2] + 4, pts[-1] + 4, fill="#60a5fa", outline="")
        c.create_text(padL, h - 8, text=f"cycle {s['wear_first']}", fill=MUTE, anchor="w", font=("Segoe UI", 8))

    def close(self):
        self.root.destroy()
        sys.stdout.flush()
        import os
        os._exit(0)                                   # stop the receiver and camera threads with the window


def main():
    ap = hub.make_parser("Drill Twin: desktop window (no web page)")
    args = ap.parse_args()
    hub.start_backend(args)
    root = tk.Tk()
    App(root)
    hub.hub_say("Desktop window open. Close the window to stop. (hub.py, the web version, must not run at the same time.)")
    root.mainloop()


if __name__ == "__main__":
    main()
