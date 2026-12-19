<div align="center">

# DRILL TWIN
### Drill bit wear and breakage detection for PCB drilling machines

*A retrofit monitor that learns what a healthy bit feels like, flags wear and breakage in real time, and tells the operator which holes to check.*

<!-- 📸 ADD HERE: banner image (1280x400 recommended) -> docs/images/banner.png -->
![Drill Twin banner](docs/images/banner.png)

<!-- 🎬 ADD HERE: demo video. Option A: upload the .mp4 to GitHub in an issue/PR comment and paste the link. Option B: keep it in docs/videos/ and link it below. -->
**[▶ Watch the 1-minute documentation video](docs/videos/drill_twin_documentation.mp4)**

![status](https://img.shields.io/badge/status-prototype-orange)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![hardware](https://img.shields.io/badge/hardware-ESP32%20%2B%20ESP32--CAM-green)

</div>

---

## Table of contents

1. [The problem](#1-the-problem)
2. [What it does](#2-what-it-does)
3. [How it works](#3-how-it-works)
4. [Hardware](#4-hardware)
5. [Repository layout](#5-repository-layout)
6. [Quick start](#6-quick-start)
7. [Running the system](#7-running-the-system)
8. [Detection logic](#8-detection-logic)
9. [Dashboard](#9-dashboard)
10. [Results and honest limits](#10-results-and-honest-limits)
11. [Troubleshooting](#11-troubleshooting)
12. [Team and acknowledgements](#12-team-and-acknowledgements)

---

## 1. The problem

Tungsten carbide micro twist drill bits used for PCB holes wear gradually and can snap without warning. A worn or broken bit can go unnoticed until a whole batch is ruined: holes go missing, hole sizes drift, and boards are rejected.

**Goal:** detect wear, abnormal drilling behaviour and sudden breakage in real time, separate normal variation from real tool failure (fewer false alarms), identify the affected drilling cycle, and notify the operator before more defective parts are produced. It must work as a **retrofit**: nothing inside the machine is changed.

<!-- 📸 ADD HERE: photo of the real setup or a PCB with missing holes -> docs/images/problem.png -->
![The problem](docs/images/problem.png)

---

## 2. What it does

| Capability | How |
|---|---|
| Learns a healthy signature | Records the first 30 healthy holes of each bit. No fixed thresholds from a book, so it adapts to any bit size or machine. |
| Detects wear and damage | Compares every hole with the healthy signature (vibration). |
| Detects sudden breakage | Very large jolt, very weak holes, or a hole that never arrives. |
| Cross-checks | Motor current, sound, temperature and camera confirm or question the vibration result. |
| Predicts | Bit health %, life left, and a stress index built from holes, vibration, load and heat. |
| Tells the operator what to do | Verdict (HEALTHY / WATCH / CHECK BIT / STOP) and which holes to check. |
| Checks the bit by picture | Camera compares the bit outline with good reference photos. |

---

## 3. How it works

```
 ┌──────────────────────────┐        Wi-Fi (UDP)        ┌────────────────────────────┐
 │ ESP32 sensor board       │ ────────────────────────► │ Laptop (Python)            │
 │  MPU6050  vibration      │   port 5005               │  learn healthy signature   │
 │  ACS712   motor current  │                           │  compare every hole        │
 │  Mic      drilling sound │                           │  decide + predict          │
 │  DHT11    temperature    │                           │  serve dashboard :8000     │
 └──────────────────────────┘                           │                            │
 ┌──────────────────────────┐        Wi-Fi (UDP)        │                            │
 │ ESP32-CAM                │ ────────────────────────► │                            │
 │  bit and hole pictures   │   port 5006               └────────────────────────────┘
 └──────────────────────────┘
```

**Design rule: the ESP32 only reads and sends. All calculation runs on the laptop.**

<!-- 📸 ADD HERE: block diagram image (export from draw.io / the video scene 4) -> docs/images/architecture.png -->
![Architecture](docs/images/architecture.png)

### Data frame (UDP, port 5005)

```
A5 5A | type (1 char) | length (uint16 LE) | millis (uint32 LE) | payload
```

| Type | Meaning | Payload |
|---|---|---|
| `V` | vibration | int16 big-endian x, y, z; 4096 counts per g at ±8 g |
| `C` | side data | uint16 LE ACS712 pin millivolts, int16 LE temperature in tenths of °C (`-1000` = no reading) |
| `A` | audio | 320 int16 LE samples at 16 kHz (`step3` only) |

Camera frames use UDP port **5006**: 3-byte header (picture number, piece number, piece count) followed by a 1400-byte JPEG piece.

---

## 4. Hardware

<!-- 📸 ADD HERE: photo of the finished hardware, clearly labelled -> docs/images/hardware.jpg -->
![Hardware](docs/images/hardware.jpg)

| Part | Used for | Connection (ESP32 Dev Module) |
|---|---|---|
| ESP32 Dev Module | Reads sensors, sends over Wi-Fi | n/a |
| MPU6050 | Vibration | SDA GPIO21, SCL GPIO22, 400 kHz I²C |
| ACS712 | Motor current | Output through a 10k/10k divider to GPIO34 (ADC1) |
| DHT11 | Temperature | GPIO4 |
| Electret mic + 2N2222 preamp | Chirping / breaking sound | GPIO35 (ADC1) |
| ESP32-CAM (AI Thinker) | Bit and hole pictures | Own Wi-Fi link, port 5006 |

Notes that saved us time:

- **ADC2 pins stop working when Wi-Fi is on.** Use ADC1 pins (GPIO32 to 39) for analog sensors.
- The ACS712 output sits near VCC/2 at zero current. Zero is **measured at startup with the motor off**. Check which version you have (5 A, 20 A or 30 A) and set the sensitivity: 0.185, 0.100 or 0.066 V per A.
- Test the ACS712 with **low-voltage DC only**. Never put mains through it for bench tests.
- Keep the motor supply on the motor loop only. It must never touch ESP32 pins.
- A bare electret capsule is very weak. Add the transistor preamp (circuit below).

<!-- 📸 ADD HERE: wiring diagram (Fritzing or hand drawn) -> docs/images/wiring.png -->
![Wiring](docs/images/wiring.png)

<details>
<summary><b>Microphone preamp (2N2222)</b></summary>

```
3V3 ──[6.8k]──┬── mic (+)
              └──[100 nF]── base (2N2222)
collector ──[330k]── base          (bias feedback)
collector ──[10k]── 3V3
emitter ── GND
collector ──────────► GPIO35 (direct)
mic (−) ── GND
```

Check the signal first with the Serial Plotter sketch before running the monitor.

</details>

---

## 5. Repository layout

Suggested layout (rename your folders to match, then fix the paths in this README):

```
drill-twin/
├── README.md
├── requirements.txt
├── firmware/
│   ├── step1/step1.ino              # vibration only
│   ├── step2/step2.ino              # + current + temperature
│   ├── step3/step3.ino              # + microphone (I2S version)
│   ├── mic_preamp/                  # analog mic sketches (plot + monitor)
│   ├── acs712_test/acs712_test.ino
│   ├── cam_udp/cam_udp.ino          # ESP32-CAM picture sender
│   └── cam_test/cam_test.ino        # camera web-server test
├── laptop/
│   ├── drill.py                     # core: features, training, Live class
│   ├── detect.py                    # real-time detector (vibration + cross-checks)
│   ├── twin/twin.py                 # dashboard (Drill Twin)
│   ├── bit/bit_check.py             # camera good/bad bit check
│   └── cam_udp/cam_view.py          # camera viewer
├── docs/
│   ├── images/                      # all screenshots and photos (see section 13)
│   └── videos/                      # demo videos
└── tools/
    └── video/video.py               # script that renders the documentation video
```

---

## 6. Quick start

### Requirements

- Python 3.10 or newer
- Arduino IDE with the **ESP32 board package** installed
- Arduino libraries: *Adafruit DHT sensor library* and *Adafruit Unified Sensor*
- A phone hotspot or router that both the laptop and the ESP32 can join

### Install the Python libraries

```bash
pip install numpy matplotlib pywavelets opencv-python pyserial
```

> The libraries above are the ones imported by the project files. Freeze your exact versions with `pip freeze > requirements.txt` before submitting.

### Configure the firmware (do this in every sketch you upload)

```cpp
const char* WIFI_NAME     = "YOUR_WIFI_NAME";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char* LAPTOP_IP     = "192.168.x.x";   // run ipconfig (Windows) or ip a (Linux)
```

> ⚠ **Never commit real Wi-Fi names or passwords.** Blank them before pushing to GitHub or pasting code anywhere public.

---

## 7. Running the system

### Step A: upload firmware

1. Select **ESP32 Dev Module**.
2. Open `firmware/step1/step1.ino` (vibration) or `step2` / `step3` for more sensors.
3. Fill in Wi-Fi details and the laptop IP, then upload.
4. In the Serial Monitor you should see `range setting: 0x10` and a line like `read N samples, 0 failed` every second.

### Step B: run the detector

```bash
python detect.py          # run live
python detect.py new      # forget the saved baseline and learn again
python detect.py show     # show current/temperature cross-check
```

The first **30 holes** are used to learn the healthy signature. If the sensor is turned or moved by more than about 10°, the saved baseline is discarded and relearned.

### Step C: open the dashboard

```bash
python twin.py            # real data
python twin.py demo       # simulated data, no hardware needed
```

Then open <http://127.0.0.1:8000>.

### Step D: camera (optional)

```bash
python cam_view.py                 # live view of the ESP32-CAM
python bit_check.py 1.2mm          # good / bad bit check, 1.2 mm reference set
```

Keys in `bit_check.py`: `r` save reference, `c` check, `x` clear, `q` quit.

<!-- 🎬 ADD HERE: short screen recording of Steps A to C working on real hardware -> docs/videos/setup_walkthrough.mp4 -->
**[▶ Setup walkthrough video](docs/videos/setup_walkthrough.mp4)**

---

## 8. Detection logic

### 8.1 Vibration (decides)

For every hole, 10 features are computed from the vibration signal:

RMS, crest factor, kurtosis, wavelet (DWT db4, level 3) energies d1, d2, d3 and a3, detail kurtosis, spectral centroid, and the rotation tone.

1. **Learn:** mean and standard deviation of each feature over 30 healthy holes.
2. **Score:** z-score per feature; the hole score is **D = max |z|**.
3. **Limit:** set from held-out healthy holes.

| Situation | Result |
|---|---|
| One hole beyond the limit | WATCH |
| 2 of the last 3 holes beyond the limit | **DAMAGE** |
| One jolt more than 3× normal strength, or two holes weaker than 0.4× | **POSSIBLE BREAK** |
| No hole for longer than 2.5× the usual period | **MISSING HOLE** |

### 8.2 Cross-checks (reduce false alarms)

| Signal | What it adds |
|---|---|
| Motor current | Rising load means a dull bit |
| Sound | Chirping (pitch above 2 kHz for 150 ms) or a burst above 4× the reference means breaking |
| Temperature | Heating trend and thermal dose |
| Camera | Bit outline compared with 8 good photos (limit 1.5× their spread) |

### 8.3 Prediction

- **Bit health:** from the D/limit trend.
- **Life left:** from the slope of that trend.
- **Stress index** = 0.35 × (holes / 300) + 0.35 × vibration + 0.15 × load + 0.15 × heat (10 °C rise = full).

<!-- 📸 ADD HERE: plot of D per hole for healthy vs worn bit (from drill_log.csv) -> docs/images/detection_plot.png -->
![Detection plot](docs/images/detection_plot.png)

---

## 9. Dashboard

Dark dashboard with a big verdict card, KPI cards (life left, job, holes checked, faulty holes), four signal cards (vibration, sound, motor current, temperature), wear per hole, bit health gauge, stress built up, and the camera view.

<!-- 📸 ADD HERE: full dashboard screenshot, HEALTHY state -> docs/images/dashboard_healthy.png -->
![Dashboard healthy](docs/images/dashboard_healthy.png)

<!-- 📸 ADD HERE: full dashboard screenshot, CHECK BIT / STOP state -> docs/images/dashboard_alert.png -->
![Dashboard alert](docs/images/dashboard_alert.png)

<!-- 📸 ADD HERE: camera bit check screenshot (good bit and chipped bit) -> docs/images/bit_check.png -->
![Bit check](docs/images/bit_check.png)

<!-- 🎬 ADD HERE: screen recording of a real drilling run reaching an alert -> docs/videos/live_run.mp4 -->
**[▶ Live drilling run](docs/videos/live_run.mp4)**

---

## 10. Results and honest limits

> Fill in the table with **real** measurements only. Do not copy simulated numbers into it.

| Test | Bit size | Holes | Detected correctly | False alarms | Notes |
|---|---|---|---|---|---|
| Healthy bit | | | | | |
| Worn bit | | | | | |
| Broken bit | | | | | |

**Please read:**

- The demo dashboard and the documentation video use **simulated** signals, labelled as such.
- Thresholds, the 300-hole life figure and the stress weights are **assumptions**. They must be calibrated on real worn and broken bits before the system is relied on.
- Real drilling data was limited. Healthy training data was simulated from published signal characteristics because of time and hardware limits.
- Camera checks were tested on drawn pictures; real bit photos need a proper reference set per bit size.
- Vibration decides. The other sensors only add evidence.

---

## 11. Troubleshooting

| Problem | Fix |
|---|---|
| About 145 samples/s, z about 3.7 g | Old sketch on the board. Upload `step1.ino`; check for `range setting: 0x10`. |
| Everything shows ALERT after moving the sensor | Orientation changed; run `python detect.py new` to relearn. |
| Laptop receives nothing | Wrong `LAPTOP_IP`, different Wi-Fi network, or firewall blocking UDP 5005. |
| ACS712 shows 13 A or junk | Zero is wrong. Use the auto-zero sketch with the motor off at startup; check the divider and sensor range. |
| Analog sensor reads nothing with Wi-Fi on | You used an ADC2 pin. Move to GPIO32 to 39. |
| DHT11 reads -100 or fails | Check wiring and pull-up, install the Adafruit libraries; the sensor itself may be faulty. |
| ESP32-CAM "Failed to connect" | IO0 to GND and press RST to enter upload mode; cross TX and RX. |
| Camera 0 pictures/s | Wrong `LAPTOP_IP` in `cam_udp.ino`; lower picture quality to reduce packet loss. |
| Mic always QUIET | Bare electret is too weak; build the preamp and check it in the Serial Plotter first. |

---

## 12. Team and acknowledgements

<!-- ✏ FILL IN: names, roles, college -->

| Name | Role |
|---|---|
| | Vibration model and firmware |
| | Dashboard |
| | Image model (drill bit images) |

Built for the problem statement **"05 Drill Bit Wear and Breakage Detection"**.

---

## 13. Where to add what (checklist, delete this section before submitting)

| # | File to add | Where it appears | What it should show |
|---|---|---|---|
| 1 | `docs/images/banner.png` | Top banner | Project name with a drill / dashboard collage, 1280×400 |
| 2 | `docs/videos/drill_twin_documentation.mp4` | Top link | The 57-second explainer video |
| 3 | `docs/images/problem.png` | Section 1 | PCB with missing holes or a broken bit photo |
| 4 | `docs/images/architecture.png` | Section 3 | Sensor boards → Wi-Fi → laptop → dashboard diagram |
| 5 | `docs/images/hardware.jpg` | Section 4 | Photo of the real setup with labels |
| 6 | `docs/images/wiring.png` | Section 4 | Wiring diagram of ESP32 + all sensors |
| 7 | `docs/videos/setup_walkthrough.mp4` | Section 7 | Screen recording: upload, run, dashboard opens |
| 8 | `docs/images/detection_plot.png` | Section 8 | D per hole, healthy vs worn, with the limit line |
| 9 | `docs/images/dashboard_healthy.png` | Section 9 | Dashboard in HEALTHY state |
| 10 | `docs/images/dashboard_alert.png` | Section 9 | Dashboard in CHECK BIT or STOP state |
| 11 | `docs/images/bit_check.png` | Section 9 | Camera view: good bit vs chipped bit |
| 12 | `docs/videos/live_run.mp4` | Section 9 | Real drilling run reaching an alert |
| 13 | Results table | Section 10 | Real numbers only |
| 14 | Team table | Section 12 | Names and roles |

**Tips**

- Keep images under about 1 MB each (PNG screenshots at 1280 px wide are enough).
- GitHub does not play large videos inline. Keep videos under 100 MB, or upload them as a release asset or to YouTube and link them.
- Name files in lowercase with underscores, no spaces, so the links do not break.
