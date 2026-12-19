DRILL TWIN HUB: everything in one program
=========================================

RUN IT
  1. Put these files in one folder (for example D:\drill_monitor\hub). Put YOUR vision_cv.py in the same folder.
  2. Install once:   pip install numpy opencv-python
  3. Turn on the sensor box (Glyph C6) and the ESP32-CAM. Laptop on the same Wi-Fi.
  4. Run:            python hub.py
     The dashboard opens at http://127.0.0.1:8000
  No hardware?       python hub.py --demo      (simulated board and camera)

WHY ONE PROGRAM
  A port can have only one listener. drill_model.py, current_web.py, vib_monitor.py and the camera tools all want UDP 5005
  or 5006. Run only hub.py, and close the others. hub.py uses the other files as parts:

     Glyph C6 --UDP 5005--> drill_model.py (current, vibration, sound, temperature -> HEALTHY / WEAR / WORN / BROKEN)
     ESP32-CAM -UDP 5006--> vision_link.py -> your vision_cv.py (picture of the bit -> GOOD / BAD)
                                   both -> hub.py joins the two verdicts -> dashboard.html in the browser

THE FILES
  hub.py          starts everything, joins the verdicts, serves the dashboard
  dashboard.html  the page you see
  drill_model.py  the multisensor model (unchanged apart from being imported)
  vision_link.py  connects your vision_cv.py; falls back to the outline check in bit_check.py
  bit_check.py    outline check against 8 good photos, and the camera picture receiver
  fake_board.py   simulated board, used by --demo

CONNECTING YOUR vision_cv.py
  The hub looks for one of these functions: check_bit, predict, classify, detect, inspect, analyse, infer, run.
  If yours has another name:   python hub.py --vision-func my_function_name
  The function gets a picture (the BGR image OpenCV uses). If it wants a file path instead, the hub detects that.
  It may return: "good"/"bad", True (good)/False (bad), {"result": "good", "confidence": 0.9}, or ("bad", 0.8).
  The dashboard shows the exact reply, so a wrong guess is easy to see. If vision_cv.py cannot be loaded, the screen says why.

HOW THE TWO VERDICTS ARE JOINED
  Sensors say BROKEN                      -> BROKEN
  Camera says BAD and sensors say WEAR/WORN -> WORN ("camera and sensors agree")
  Camera says BAD, sensors say healthy    -> CHECK BIT (look at it yourself)
  Otherwise the sensor verdict is shown. The camera looks about 1 s after each drilling cycle ends.
  A camera verdict counts for 2 cycles.

TEACHING IT (each new bit): machine OFF 3 s, machine ON not drilling 8 s, then 8 good holes.
  After changing the bit press New bit on the screen.

IF SOMETHING LOOKS WRONG
  A pill at the top is grey      that sensor sends nothing: check power, Wi-Fi, the sketch's laptop IP.
  "camera port 5006 not available" another program (bit_check.py, twin.py) is holding the port: close it.
  Camera card empty              the camera is not sending to this laptop, or the Camera pill is grey.
  Logs of every cycle            drill_logs\cycles_*.csv and events_*.csv (use them to tune the limits).

HONEST STATUS
  Tested only with simulated data and a stand-in camera model. The limits are assumptions until tuned on real bits.
  The screen advises only; it does not stop the machine.

Black dashboard, also on your phone
  python hub.py --share
  The window prints an address such as http://192.168.4.2:8000 . Open it on any phone or tablet
  joined to the same Wi-Fi (the DrillCAM network). Without --share only this laptop can open it.
  Anyone who can open it can press New bit / Learn again, so use --share only on your own network.
  If the phone cannot open it, allow Python through the Windows firewall (private and public).

Desktop window instead of a web page (lowest delay)
  python hub_gui.py            real sensor box and camera
  python hub_gui.py --demo     simulated, to look around
  No web server and no browser: the camera picture goes straight from memory onto the window.
  Nothing new to install (tkinter comes with Python on Windows).
  Use EITHER hub_gui.py OR hub.py, never both at once (they use the same ports).
  Close the window to stop. Mouse wheel scrolls the page on a small screen.
