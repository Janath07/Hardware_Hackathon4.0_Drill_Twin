"""Current sensor on a local web page (digital twin, current only).

Needs only standard Python and current_monitor.py in the same folder.
Works with current_c3.ino sending UDP to port 5005.

  python current_web.py          then open http://127.0.0.1:8000 in the browser
  python current_web.py 1.2      use a fixed HIGH limit of 1.2 A (still learns the zero first)

The page asks this program for the latest state a few times per second.
The "Learn again" button repeats the zero and idle steps.
"""
import json
import socket
import statistics
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import current_monitor as cm            # the packet reader and the settings

WEB_PORT = 8000
HISTORY = 300                           # points kept for the graph (about 30 seconds)

lock = threading.Lock()
fixed_limit = float(sys.argv[1]) if len(sys.argv) > 1 else None


def fresh_state():
    return dict(phase="zero", phase_start=None, zero=None, idle=None, limit=fixed_limit,
                amps=0.0, volts=0.0, state="LOW", history=[], rate=0, lost=0,
                last_data=0.0, zero_list=[], idle_list=[])


S = fresh_state()


def message(s):
    now = time.time()
    left = lambda total: max(total - (now - (s["phase_start"] or now)), 0)
    if s["phase"] == "zero":
        return f"Step 1 of 3: motor OFF. Measuring the zero point ... {left(cm.ZERO_SECONDS):.0f} s"
    if s["phase"] == "wait":
        return f"Step 2 of 3: switch the motor ON now (not drilling) ... {left(cm.WAIT_SECONDS):.0f} s"
    if s["phase"] == "idle":
        return f"Step 3 of 3: motor idle. Learning the normal current ... {left(cm.IDLE_SECONDS):.0f} s"
    return "Monitoring"


def process(volts):
    """Feed one averaged sensor voltage into the state machine."""
    with lock:
        s = S
        s["volts"] = volts
        now = time.time()
        s["phase_start"] = s["phase_start"] or now
        elapsed = now - s["phase_start"]

        if s["phase"] == "zero":
            s["zero_list"].append(volts)
            if elapsed >= cm.ZERO_SECONDS:
                s["zero"] = statistics.median(s["zero_list"])
                if fixed_limit is not None:
                    s["phase"] = "run"
                else:
                    s["phase"], s["phase_start"] = "wait", None
            return

        amps = (volts - s["zero"]) / cm.SENSITIVITY
        if abs(amps) < cm.DEADBAND_A:
            amps = 0.0
        if cm.SHOW_MAGNITUDE:
            amps = abs(amps)
        s["amps"] = amps
        s["history"] = (s["history"] + [round(amps, 3)])[-HISTORY:]

        if s["phase"] == "wait":
            if elapsed >= cm.WAIT_SECONDS:
                s["phase"], s["phase_start"] = "idle", None
        elif s["phase"] == "idle":
            s["idle_list"].append(amps)
            if elapsed >= cm.IDLE_SECONDS:
                s["idle"] = statistics.median(s["idle_list"])
                s["limit"] = max(cm.IDLE_TIMES * s["idle"], s["idle"] + cm.MIN_RISE_A)
                s["phase"] = "run"
        else:
            if s["state"] == "LOW" and amps > s["limit"]:
                s["state"] = "HIGH"
            elif s["state"] == "HIGH" and amps < cm.RELEASE * s["limit"]:
                s["state"] = "LOW"


def receiver():
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 20)
    sock.bind(("", cm.PORT))
    sock.settimeout(0.5)
    recent, last_ms, got, rate_start = [], None, 0, time.time()
    while True:
        try:
            data, _ = sock.recvfrom(2048)
        except socket.timeout:
            continue
        for millis, pin_mv in cm.read_packets(data):
            with lock:
                S["last_data"] = time.time()
                if last_ms is not None and millis != 0:
                    gap = (millis - last_ms) & 0xFFFFFFFF
                    if cm.PACKET_MS * 2 < gap < 5000:
                        S["lost"] += int(gap / cm.PACKET_MS) - 1
            last_ms = millis
            got += 1
            recent = (recent + [cm.sensor_volts(pin_mv)])[-cm.AVERAGE:]
            if len(recent) == cm.AVERAGE:
                process(sum(recent) / len(recent))
        if time.time() - rate_start >= 1.0:
            with lock:
                S["rate"] = int(got / (time.time() - rate_start))
            got, rate_start = 0, time.time()


def snapshot():
    with lock:
        s = dict(S)
        s["online"] = time.time() - s["last_data"] < 2
        s["message"] = message(s)
        s.pop("zero_list"), s.pop("idle_list"), s.pop("phase_start")
        s["full_scale"] = cm.BAR_FULL_A
        return s


PAGE = """<!doctype html><html><head><meta charset="utf-8"><title>Drill Twin: motor current</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#111113;color:#ececef;font-family:Inter,Segoe UI,Arial,sans-serif}
.wrap{max-width:1000px;margin:0 auto;padding:28px}
h1{font-size:22px;letter-spacing:.5px;margin:0 0 4px}h1 b{color:#d9694c}
.sub{color:#9d9da5;margin-bottom:22px;font-size:14px}
.card{background:#1c1c1f;border:1px solid #333338;border-radius:16px;padding:22px}
.row{display:grid;grid-template-columns:1.2fr 1fr 1fr;gap:16px;margin-bottom:16px}
.big{font-size:64px;font-weight:800;line-height:1}.unit{font-size:22px;color:#9d9da5;margin-left:6px}
.label{color:#9d9da5;font-size:13px;margin-bottom:10px}
.pill{display:inline-block;padding:10px 26px;border-radius:12px;font-size:34px;font-weight:800}
.LOW{background:#1e5b3f}.HIGH{background:#b4442f}.LEARN{background:#3b3b42}
.msg{font-size:18px;margin:6px 0 0}
.stat{font-size:28px;font-weight:700}
canvas{width:100%;height:240px;display:block}
.dim{color:#9d9da5;font-size:13px}
button{background:#2a2a2f;color:#ececef;border:1px solid #44444b;border-radius:10px;padding:10px 16px;font-size:14px;cursor:pointer}
button:hover{background:#34343a}.offline{color:#e5a94a}
</style></head><body><div class="wrap">
<h1>DRILL <b>TWIN</b> &middot; motor current</h1><div class="sub" id="status">connecting ...</div>
<div class="row">
 <div class="card"><div class="label">Current</div><div><span class="big" id="amps">--</span><span class="unit">A</span></div>
  <div class="dim" id="volts"></div></div>
 <div class="card"><div class="label">Level</div><span class="pill LEARN" id="state">--</span>
  <div class="msg dim" id="limit"></div></div>
 <div class="card"><div class="label">Link</div><div class="stat" id="rate">--</div><div class="dim">packets per second</div>
  <div class="dim" id="lost"></div></div>
</div>
<div class="card"><div class="label">Last 30 seconds (dashed line = HIGH limit)</div><canvas id="c" width="1000" height="240"></canvas></div>
<p><button onclick="fetch('/relearn',{method:'POST'})">Learn again (motor OFF first)</button></p>
</div><script>
const $=id=>document.getElementById(id);
function draw(h,limit,full){
 const c=$('c'),x=c.getContext('2d'),W=c.width,H=c.height;x.clearRect(0,0,W,H);
 const top=Math.max(full*0.5,(limit||0)*1.6,Math.max(0,...h)*1.15,0.5);
 const Y=v=>H-10-(v/top)*(H-20);
 x.strokeStyle='#333338';x.lineWidth=1;for(let i=0;i<=4;i++){const y=10+i*(H-20)/4;x.beginPath();x.moveTo(0,y);x.lineTo(W,y);x.stroke();
  x.fillStyle='#777';x.font='12px sans-serif';x.fillText((top-top*i/4).toFixed(1)+' A',4,y-3)}
 if(limit){x.strokeStyle='#e5a94a';x.setLineDash([8,6]);x.lineWidth=2;x.beginPath();x.moveTo(0,Y(limit));x.lineTo(W,Y(limit));x.stroke();x.setLineDash([])}
 if(h.length>1){x.strokeStyle='#6fb7ff';x.lineWidth=2.5;x.beginPath();h.forEach((v,i)=>{const px=W-(h.length-1-i)/299*W;i?x.lineTo(px,Y(v)):x.moveTo(px,Y(v))});x.stroke()}
}
async function tick(){
 try{const s=await (await fetch('/state')).json();
  $('status').className='sub'+(s.online?'':' offline');
  $('status').textContent=s.online?s.message:'No data from the board. Check Wi-Fi, LAPTOP_IP in the sketch and the firewall.';
  const run=s.phase==='run';
  $('amps').textContent=run||s.phase!=='zero'?s.amps.toFixed(2):'--';
  $('volts').textContent=s.volts?('sensor '+s.volts.toFixed(3)+' V'+(s.zero?'   zero '+s.zero.toFixed(3)+' V':'')):'';
  $('state').textContent=run?s.state:'LEARNING';$('state').className='pill '+(run?s.state:'LEARN');
  $('limit').textContent=run&&s.limit?('HIGH above '+s.limit.toFixed(2)+' A'):'';
  $('rate').textContent=s.rate;$('lost').textContent='lost packets: '+s.lost;
  draw(s.history,run?s.limit:null,s.full_scale);
 }catch(e){$('status').textContent='Cannot reach the program. Is current_web.py running?'}
 setTimeout(tick,200)}
tick();
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, body, kind="text/html; charset=utf-8", code=200):
        data = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path == "/state":
            self.send(json.dumps(snapshot()), "application/json")
        elif self.path in ("/", "/index.html"):
            self.send(PAGE)
        else:
            self.send("not found", "text/plain", 404)

    def do_POST(self):
        global S
        if self.path == "/relearn":
            with lock:
                keep = (S["last_data"], S["rate"], S["lost"])
                S = fresh_state()
                S["last_data"], S["rate"], S["lost"] = keep
            self.send("ok", "text/plain")
        else:
            self.send("not found", "text/plain", 404)


def main():
    threading.Thread(target=receiver, daemon=True).start()
    server = ThreadingHTTPServer(("127.0.0.1", WEB_PORT), Handler)    # only this laptop can open it
    print(f"Open http://127.0.0.1:{WEB_PORT} in your browser. Waiting for the board on UDP port {cm.PORT} ...")
    print("Step 1: keep the motor OFF for 3 seconds when the data starts. Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
