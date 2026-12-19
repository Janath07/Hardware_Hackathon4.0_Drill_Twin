<div align="center">

# DRILL TWIN
### Intelligent Drill Bit Wear and Breakage Monitoring for PCB Drilling Machines

**A retrofit monitoring system that analyses drilling vibration and supporting sensor signals to identify abnormal tool behaviour and alert the operator.**

![Status](https://img.shields.io/badge/status-prototype-orange)
![Python](https://img.shields.io/badge/Python-3.10%2B-blue)
![Hardware](https://img.shields.io/badge/Hardware-ESP32%20%2B%20ESP32--CAM-green)
![PCB](https://img.shields.io/badge/PCB-KiCad-blue)

</div>

---

## 1. Project overview

DRILL TWIN is a retrofit monitoring concept for PCB drilling machines. Small tungsten-carbide drill bits can gradually wear or break during production. If a damaged bit is not noticed, it can produce missing holes, inconsistent hole quality and rejected boards.

The project aims to monitor drilling behaviour without modifying the internal mechanical structure of the drilling machine. Sensors mounted to the machine collect operating data. An ESP32 sends the data wirelessly to a laptop, where Python software processes the signals, evaluates each drilling cycle and presents operator-facing status information.

The intended outputs include drill condition alerts, affected-cycle information and supporting indicators such as vibration trend, motor load, temperature and camera inspection.

> **Development status:** This repository contains project documentation, KiCad PCB design sources, Gerber/drill manufacturing exports, a STEP CAD model and prototype photographs. The complete firmware/software source package and validated real-drilling performance results are not represented as complete by these files alone.

## 2. Problem and intended users

### Problem

PCB micro-drill bits are subject to gradual wear and sudden breakage. A failure may remain unnoticed until defective boards have already been produced. Manual inspection alone may not identify every developing fault in time.

### Intended users

- PCB drilling machine operators
- PCB manufacturing and process engineers
- Production quality-control teams
- Maintenance technicians

### Project objective

Develop a non-invasive monitoring add-on that can identify abnormal drilling signatures, flag possible tool damage and help an operator decide when to inspect or stop the machine.

## 3. System architecture

```text
  Machine-mounted sensor unit                 Laptop / edge computer
  ┌────────────────────────────┐   Wi-Fi/UDP   ┌─────────────────────────────┐
  │ ESP32 sensor controller   │ ────────────► │ Python data receiver        │
  │                            │   UDP 5005    │ Signal processing           │
  │ MPU6050  - vibration       │               │ Healthy-signature learning  │
  │ ACS712   - motor current   │               │ Per-cycle anomaly scoring   │
  │ Microphone - sound         │               │ Cross-checks and alerts     │
  │ DHT11    - temperature     │               │ Dashboard                   │
  └────────────────────────────┘               └─────────────────────────────┘
                                                            ▲
  ┌────────────────────────────┐   Wi-Fi/UDP                │
  │ ESP32-CAM                  │ ────────────────────────────┘
  │ Drill-bit / hole images    │             UDP 5006
  └────────────────────────────┘
```

**Processing split:** the ESP32 is intended to acquire and transmit sensor data. Signal analysis, detection logic and dashboard processing run on the laptop.

### Data transport described by the firmware documentation

- Sensor data: UDP port `5005`
- Camera image fragments: UDP port `5006`
- Dashboard: `http://127.0.0.1:8000`

The documented sensor packet uses a start marker (`A5 5A`), a packet type, payload length, timestamp and payload. Packet types described in the project documentation include vibration (`V`), side data (`C`) and audio (`A`, in the microphone-enabled firmware version).

## 4. Hardware

The documented design uses the following modules:

| Component | Intended role |
|---|---|
| ESP32 development board | Sensor acquisition and wireless data transmission |
| MPU6050 | Vibration measurement |
| ACS712 | Motor-current measurement |
| Electret microphone with 2N2222 preamplifier | Drilling sound monitoring |
| DHT11 | Temperature monitoring |
| ESP32-CAM (AI Thinker) | Drill-bit and hole image capture |
| Custom PCB | Sensor and controller interconnection |
| 3D-printed enclosure / mechanical parts | Physical mounting and protection |

### Wiring information in the current design documentation

The original firmware notes describe the following connections for an **ESP32 Dev Module**:

| Module | Signal | Documented connection |
|---|---|---|
| MPU6050 | SDA / SCL | GPIO 21 / GPIO 22 |
| ACS712 | Analog output via 10k/10k divider | GPIO 34 (ADC1) |
| DHT11 | Data | GPIO 4 |
| Microphone preamplifier | Analog output | GPIO 35 (ADC1) |
| ESP32-CAM | Image transport | Separate Wi-Fi link, UDP 5006 |

**Board compatibility must be confirmed before wiring or flashing.** The FirmGen planning screenshot identifies an ESP32-C6 target, while the existing README wiring notes describe a classic ESP32 Dev Module. These boards do not have interchangeable pin assignments. Confirm the actual board fitted to the prototype and update the firmware pin map accordingly.

Additional electrical notes:

- On classic ESP32 boards, use ADC1 pins for analog measurements when Wi-Fi is active; ADC2 use can conflict with Wi-Fi.
- Measure the ACS712 zero-current offset at startup with the motor off and configure the sensitivity for the actual ACS712 variant.
- Keep motor power wiring separate from ESP32 GPIO connections. Use suitable signal conditioning and common-ground arrangements as required by the circuit.
- Bench-test the ACS712 using low-voltage DC only. Do not route mains voltage through a sensor module for bench testing.
- A bare electret microphone generally needs a preamplifier; verify its output with a scope or serial plot before using it for detection.

See the PCB source, Gerbers and CAD sections below for the supplied design files.

## 5. Detection approach

The documented software design uses vibration as the primary decision signal, with current, sound, temperature and camera information as supporting evidence.

### Healthy baseline

The documented detector is designed to learn a baseline from the first 30 healthy drilling holes for a bit. It calculates feature statistics from those samples and compares later cycles against the learned reference.

**Important:** the FirmGen planning screenshot notes a discrepancy between a 30-hole baseline procedure in the root README and a separate short training sequence described in another project guide. Confirm the actual training procedure in the firmware and detector implementation before using the system.

### Vibration features

The project documentation describes features including:

- RMS and crest factor
- Kurtosis
- Discrete wavelet transform energies (db4, level 3)
- Detail kurtosis
- Spectral centroid
- Rotation-related spectral tone

A per-hole anomaly score is documented as the maximum absolute feature z-score:

`D = max(|z|)`

The score is compared with a limit established from held-out healthy samples.

### Supporting signals

| Signal | Intended contribution |
|---|---|
| Motor current | Indicates changes in drilling load |
| Sound | May identify abnormal chirping or impact-like events |
| Temperature | Tracks heating trend |
| Camera | Compares drill-bit appearance against reference images |

### Operator status

The documentation describes operator-facing conditions such as `HEALTHY`, `WATCH`, `CHECK BIT` and `STOP`. Exact thresholds and transitions must be checked against the final running implementation.

## 6. Software and dashboard

The planned laptop-side software is Python-based and includes:

- UDP data reception
- Sensor packet decoding
- Vibration feature extraction
- Healthy-baseline training
- Anomaly detection and supporting-sensor checks
- Camera image reception and inspection
- A browser-based monitoring dashboard

The dashboard is intended to show the overall verdict, drilling-cycle information, sensor indicators, wear trend, estimated bit health and camera view.

The dashboard and prediction features should be treated as prototype functions until verified with real machine data. In particular, estimated remaining life is not a validated guarantee of tool life.

## 7. PCB design files

The KiCad project source is stored in [`docs/pcb/kicad_source/`](docs/pcb/kicad_source/).

| File | Description |
|---|---|
| [`HH_4_0.kicad_pro`](docs/pcb/kicad_source/HH_4_0.kicad_pro) | KiCad project settings |
| [`HH_4_0.kicad_pcb`](docs/pcb/kicad_source/HH_4_0.kicad_pcb) | PCB layout |
| [`HH_4_0.kicad_sch`](docs/pcb/kicad_source/HH_4_0.kicad_sch) | Schematic |

### Manufacturing exports

The exported Gerber and drill files are in [`docs/pcb/gerbers/`](docs/pcb/gerbers/).

| File | Layer / purpose |
|---|---|
| `HH_4_0_single-F_Cu.gbr` | Front copper |
| `HH_4_0_single-B_Cu.gbr` | Back copper |
| `HH_4_0_single-F_Mask.gbr` | Front solder mask |
| `HH_4_0_single-B_Mask.gbr` | Back solder mask |
| `HH_4_0_single-F_Silkscreen.gbr` | Front silkscreen |
| `HH_4_0_single-B_Silkscreen.gbr` | Back silkscreen |
| `HH_4_0_single-F_Paste.gbr` | Front paste |
| `HH_4_0_single-B_Paste.gbr` | Back paste |
| `HH_4_0_single-Edge_Cuts.gbr` | Board outline |
| `HH_4_0_single-job.gbrjob` | Gerber job/settings file |
| `HH_4_0_single-PTH.drl` | Plated-hole drill data |
| `HH_4_0_single-NPTH.drl` | Non-plated-hole drill data |

Before ordering a PCB, open the Gerbers in a viewer and confirm layer alignment, board outline, dimensions, drill sizes and fabrication settings with the manufacturer.

### KiCad library dependency

The supplied PCB/schematic reference custom PCBCupid symbol and footprint libraries. The actual custom library folders were not part of the uploaded source package. The supplied footprint-table file also contained a machine-specific Windows path and was not included in the portable project bundle. Add the required symbol and footprint libraries and configure portable paths before expecting the project to open without missing-library warnings on another computer.

## 8. CAD model

The exported SolidWorks STEP model is available here:

- [`final.STEP`](docs/cad/final.STEP)

The STEP file can be opened in compatible CAD software for inspection and mechanical integration work.

## 9. Prototype photographs

The following photographs document the prototype electronics, enclosure and assembly work.

![ESP32 sensor prototype assembled on a breadboard](docs/images/hardware_breadboard_setup.webp)

*ESP32 sensor prototype assembled on a breadboard.*

![Prototype enclosure shown with FirmGen development environment](docs/images/prototype_firmgen_setup.webp)

*Prototype enclosure and development environment.*

![Prototype electronics assembly work](docs/images/prototype_assembly_work.webp)

*Electronics assembly during prototype development.*

![Close-up of soldering and electronics integration](docs/images/electronics_soldering_work.webp)

*Close-up of soldering and electronics integration.*

A FirmGen planning/task-list screenshot is also included:

![FirmGen project task list](docs/images/firmgen_task_list.webp)

**FirmGen screenshot context:** the screenshot states that there was no saved active task list and that the displayed checklist was proposed rather than a verified implementation-status report. It is included as planning evidence only.

## 10. Repository structure

```text
DrillTwin/
├── README.md
├── PCB_UPLOAD_NOTES.txt
└── docs/
    ├── cad/
    │   └── final.STEP
    ├── images/
    │   ├── electronics_soldering_work.webp
    │   ├── firmgen_task_list.webp
    │   ├── hardware_breadboard_setup.webp
    │   ├── prototype_assembly_work.webp
    │   └── prototype_firmgen_setup.webp
    └── pcb/
        ├── gerbers/
        │   ├── *.gbr
        │   ├── *.gbrjob
        │   └── *.drl
        └── kicad_source/
            ├── HH_4_0.kicad_pro
            ├── HH_4_0.kicad_pcb
            └── HH_4_0.kicad_sch
```

Firmware, laptop-side Python source, FirmGen exported chat, team photograph and demonstration video should be added to the repository when those files are ready. Do not assume they are included in this package unless their files are present.

## 11. Build and setup

### Prerequisites

- Python 3.10 or newer
- Arduino IDE with the appropriate ESP32 board support package
- A Wi-Fi router or phone hotspot shared by the ESP32 and laptop
- Required Arduino libraries for the sensors used by the selected firmware
- Python packages used by the laptop-side implementation

The project documentation lists these Python packages:

```bash
pip install numpy matplotlib PyWavelets opencv-python pyserial
```

Install any additional packages imported by the actual source files. For a reproducible setup, record the tested versions in `requirements.txt`.

### Configure network settings

In each applicable firmware sketch, configure the Wi-Fi credentials and laptop IP address:

```cpp
const char* WIFI_NAME     = "YOUR_WIFI_NAME";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char* LAPTOP_IP     = "192.168.x.x";
```

Find the laptop IP address using `ipconfig` on Windows or `ip a` on Linux. Never commit real Wi-Fi passwords or private credentials to GitHub.

### Firmware and application launch

The project documentation describes the following intended workflow. The exact sketch paths and commands must be matched to the final firmware/software source added to the repository:

1. Select the correct ESP32 board target and port in Arduino IDE.
2. Configure Wi-Fi credentials and laptop IP in the firmware.
3. Upload the selected sensor firmware.
4. Start the laptop-side UDP receiver and detector.
5. Start the dashboard and open `http://127.0.0.1:8000`.
6. Start the optional camera receiver and image inspection tool.

The earlier development notes refer to commands such as `python detect.py`, `python detect.py new`, `python twin.py` and `python twin.py demo`. These commands will work only when the corresponding Python files are included in the repository and run from their correct directories.

## 12. Validation, results and limitations

The project is a prototype. Real performance must be established through controlled tests using healthy, worn and broken drill bits.

| Test condition | Bit size | Holes tested | Correct detections | False alarms | Notes |
|---|---:|---:|---:|---:|---|
| Healthy bit | — | — | — | — | Add measured results |
| Worn bit | — | — | — | — | Add measured results |
| Broken bit | — | — | — | — | Add measured results |

Do not enter simulated values as measured results.

Known limitations documented during development:

- The available healthy training data was limited; some development data was simulated using published signal characteristics.
- Detection thresholds, the nominal 300-hole life figure and stress-index weights are assumptions until calibrated on real drilling data.
- Camera checks were tested with drawn/reference images; real drill-bit photographs are required for each supported bit size.
- Camera inspection is supporting evidence; the documented detection design uses vibration as the primary decision signal.
- ESP32 board selection, sensor pin mapping and baseline-training procedure need to be reconciled across the firmware and documentation.
- Gerber files should be independently reviewed before fabrication.

## 13. Troubleshooting notes

| Symptom | Checks |
|---|---|
| Laptop receives no sensor data | Confirm laptop IP, shared Wi-Fi network, UDP port 5005 and firewall rules |
| Camera frames are missing | Confirm camera IP, UDP port 5006, packet fragmentation and reassembly |
| Analog readings fail while Wi-Fi is active | Confirm the selected ADC pin is supported with Wi-Fi on for the exact ESP32 variant |
| ACS712 reading is offset | Recalibrate zero with motor off; verify divider and sensor sensitivity |
| Temperature readings are invalid | Check sensor wiring, pull-up and library configuration |
| Baseline reports abnormal values after moving sensor | Check mounting/orientation and retrain the healthy baseline |
| Camera upload fails | Check the ESP32-CAM upload-mode procedure and TX/RX wiring |

## 14. Team and acknowledgements

Add the project team members and their contributions below.

| Name | Role / contribution |
|---|---|
| To be added | Sensor firmware and vibration analysis |
| To be added | Dashboard and laptop-side software |
| To be added | PCB, hardware integration and enclosure |
| To be added | Camera / image inspection |

Built for the problem statement **“05 – Drill Bit Wear and Breakage Detection.”**

---

## License

Add the license selected by the project team before publishing or reusing this repository.
