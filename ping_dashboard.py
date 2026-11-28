import os
import sys
import re
import csv
import json
import time
import socket
import threading
import subprocess
import webbrowser
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import ThreadingHTTPServer as HTTPServer, BaseHTTPRequestHandler

# shows the servers your PC is connected to right now, pings them and maps them
INTERVAL = 3          # seconds between ping rounds
SCAN_EVERY = 5        # seconds between connection scans
FORGET_AFTER = 60     # drop a server this long after its connection closed
MAX_TARGETS = 60      # cap on servers pinged at once
HISTORY = 100         # pings kept per server
TIMEOUT_MS = 1000
HERE = os.path.dirname(os.path.abspath(__file__))
HTML_PATH = os.path.join(HERE, "dashboard.html")
# optional settings.json next to this file (not committed): {"port": 8799, "location": {"lat":..,"lon":..,"city":..,"country":..}}
SETTINGS_PATH = os.path.join(HERE, "settings.json")
SETTINGS = json.load(open(SETTINGS_PATH, encoding="utf-8")) if os.path.exists(SETTINGS_PATH) else {}
PORT = SETTINGS.get("port", 8799)
MY_LOCATION = SETTINGS.get("location")   # None = work it out from your public IP at start-up
WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"
NO_WINDOW = 0x08000000 if WINDOWS else 0   # hide console windows on Windows

targets = {}          # ip -> {ip, host, procs, ports, seen, hist, geo}
router = {"ip": None, "hist": []}
lock = threading.Lock()
pool = ThreadPoolExecutor(max_workers=24)
pending_geo = set()
ipgeo = {}            # ip -> location of servers and route hops
trace_pool = ThreadPoolExecutor(max_workers=4)

# airport codes used in server names -> lat, lon, city, country
AIRPORTS = {
    "kul": (3.14, 101.69, "Kuala Lumpur", "Malaysia"), "sin": (1.35, 103.82, "Singapore", "Singapore"),
    "jhb": (1.49, 103.74, "Johor Bahru", "Malaysia"), "pen": (5.41, 100.33, "Penang", "Malaysia"),
    "bkk": (13.75, 100.50, "Bangkok", "Thailand"), "cgk": (-6.21, 106.85, "Jakarta", "Indonesia"),
    "hkg": (22.32, 114.17, "Hong Kong", "Hong Kong"), "mnl": (14.60, 120.98, "Manila", "Philippines"),
    "del": (28.61, 77.21, "Delhi", "India"), "bom": (19.08, 72.88, "Mumbai", "India"),
    "maa": (13.08, 80.27, "Chennai", "India"), "nrt": (35.68, 139.69, "Tokyo", "Japan"),
    "tyo": (35.68, 139.69, "Tokyo", "Japan"), "syd": (-33.87, 151.21, "Sydney", "Australia"),
    "lax": (34.05, -118.24, "Los Angeles", "USA"), "sjc": (37.34, -121.89, "San Jose", "USA"),
    "iad": (38.95, -77.45, "Ashburn", "USA"), "fra": (50.11, 8.68, "Frankfurt", "Germany"),
    "ams": (52.37, 4.90, "Amsterdam", "Netherlands"), "lhr": (51.51, -0.13, "London", "UK"),
    "singapore": (1.35, 103.82, "Singapore", "Singapore"), "cyberjaya": (2.92, 101.65, "Cyberjaya", "Malaysia"),
    "kualalumpur": (3.14, 101.69, "Kuala Lumpur", "Malaysia"), "johor": (1.49, 103.74, "Johor Bahru", "Malaysia"),
    "penang": (5.41, 100.33, "Penang", "Malaysia"), "hongkong": (22.32, 114.17, "Hong Kong", "Hong Kong"),
    "tokyo": (35.68, 139.69, "Tokyo", "Japan"), "sgp": (1.35, 103.82, "Singapore", "Singapore"),
}


def run(cmd, timeout=10):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                          errors="replace", timeout=timeout, creationflags=NO_WINDOW).stdout


def is_public(ip):
    if ":" in ip:
        low = ip.lower()
        return not (low == "::1" or low.startswith(("fe80", "fc", "fd", "::ffff:127", "::")))
    a, b = [int(x) for x in ip.split(".")[:2]]
    return not (a in (0, 10, 127) or a >= 224 or (a == 192 and b == 168) or (a == 172 and 16 <= b <= 31)
                or (a == 169 and b == 254) or (a == 100 and 64 <= b <= 127))


def find_gateway():
    if MAC:
        # "gateway: 192.168.1.1"
        m = re.search(r"gateway:\s*(\d+\.\d+\.\d+\.\d+)", run(["route", "-n", "get", "default"]))
        return m.group(1) if m else None
    # default route line in the routing table: 0.0.0.0  0.0.0.0  <gateway>  <interface>  <metric>
    out = run(["route", "print", "-4", "0.0.0.0"])
    m = re.search(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)\s", out, re.M)
    return m.group(1) if m else None


def find_location():
    # settings.json wins; otherwise the IP lookup (city of your internet provider, roughly)
    global MY_LOCATION
    if MY_LOCATION:
        return MY_LOCATION
    try:
        with urllib.request.urlopen("http://ip-api.com/json/?fields=lat,lon,city,country", timeout=8) as r:
            g = json.load(r)
        found = {"lat": g["lat"], "lon": g["lon"], "city": g.get("city", ""), "country": g.get("country", ""), "src": "ip"}
    except Exception as e:
        print("could not look up your location:", e)
        found = {"lat": 0.0, "lon": 0.0, "city": "unknown", "country": "", "src": "ip"}
    with lock:
        if not MY_LOCATION:   # a device/manual location may have arrived while we were asking
            MY_LOCATION = found
    return MY_LOCATION


def save_device_location(lat, lon, acc, src="device"):
    # the browser page shares its location here (device = from the OS, manual = you picked it on the map),
    # so the wallpaper, which can't ask for location, uses it too
    global MY_LOCATION
    old = MY_LOCATION or {}
    if src == "device" and (old.get("src") == "manual" or acc > 1000):
        return   # a spot you picked yourself wins; rough fixes (Wi-Fi off, IP-based) aren't worth saving
    moved = abs(old.get("lat", 999) - lat) + abs(old.get("lon", 999) - lon)
    if old.get("src") == src and moved < 0.01:   # under ~1 km: nothing to save
        return
    near = moved < 0.3   # keep the city name only if we're still in the same area
    MY_LOCATION = {"lat": round(lat, 4), "lon": round(lon, 4), "city": old.get("city", "") if near else "",
                   "country": old.get("country", "") if near else "", "src": src, "acc": round(acc)}
    SETTINGS["location"] = MY_LOCATION
    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
        json.dump(SETTINGS, f, indent=2)
    texture_wake.set()   # fetch the sharp close-up for the new place


def mac_connections():
    # lsof lines: COMMAND PID USER FD TYPE DEVICE SIZE NODE NAME, NAME = local->remote (ESTABLISHED)
    conns = []
    for line in run(["lsof", "-nP", "-iTCP", "-sTCP:ESTABLISHED"], timeout=20).splitlines()[1:]:
        m = re.search(r"->\[?([0-9a-fA-F:.]+?)(?:%\w+)?\]?:(\d+)\s+\(ESTABLISHED\)", line)
        parts = line.split()
        if m and len(parts) > 2:
            conns.append((m.group(1), int(m.group(2)), parts[0].replace("\\x20", " ")))
    return conns


def scan_connections():
    # established TCP connections -> remote ip, port, app name
    if MAC:
        found = {}
        for ip, port, app in mac_connections():
            if is_public(ip):
                e = found.setdefault(ip, {"procs": set(), "ports": set()})
                e["procs"].add(app)
                e["ports"].add(port)
        return found
    names = {}
    for row in csv.reader(run(["tasklist", "/fo", "csv", "/nh"]).splitlines()):
        if len(row) > 1:
            names[row[1]] = row[0].replace(".exe", "")
    found = {}
    conns = []   # (remote ip, remote port, pid)
    lines = run(["netstat", "-ano", "-p", "TCP"]).splitlines() + run(["netstat", "-ano", "-p", "TCPv6"]).splitlines()
    for line in lines:
        parts = line.split()
        if len(parts) != 5 or parts[3] != "ESTABLISHED":
            continue
        m = re.match(r"\[?([0-9a-fA-F:.]+?)(?:%\d+)?\]?:(\d+)$", parts[2])
        if m:
            conns.append((m.group(1), int(m.group(2)), parts[4]))
    if not any("ESTABLISHED" in l for l in lines):
        ps = run(["powershell", "-NoProfile", "-Command",
                  "Get-NetTCPConnection -State Established | % { \"$($_.RemoteAddress) $($_.RemotePort) $($_.OwningProcess)\" }"], timeout=20)
        for line in ps.splitlines():
            parts = line.split()
            if len(parts) == 3 and parts[1].isdigit():
                conns.append((parts[0], int(parts[1]), parts[2]))
    for ip, port, pid in conns:
        if not is_public(ip):
            continue
        parts = [None, None, None, None, pid]
        e = found.setdefault(ip, {"procs": set(), "ports": set()})
        e["procs"].add(names.get(parts[4], "pid " + parts[4]))
        e["ports"].add(port)
    return found


def scan_loop():
    while True:
        try:
            found = scan_connections()
        except Exception as e:
            print("scan failed:", e)
            found = {}
        now = time.time()
        with lock:
            for ip, e in found.items():
                t = targets.get(ip)
                if not t:
                    if len(targets) >= MAX_TARGETS:
                        continue
                    t = targets[ip] = {"ip": ip, "procs": set(), "ports": set(), "hist": [], "route": None}
                    pending_geo.add(ip)
                    trace_pool.submit(trace, ip)
                t["procs"] |= e["procs"]
                t["ports"] |= e["ports"]
                t["seen"] = now
            for ip in [ip for ip, t in targets.items() if now - t["seen"] > FORGET_AFTER]:
                del targets[ip]
        time.sleep(SCAN_EVERY)


def icmp_ping(ip):
    if WINDOWS:
        cmd = ["ping", "-n", "1", "-w", str(TIMEOUT_MS), ip]
    elif ":" in ip:
        cmd = ["ping6", "-c", "1", ip]                       # macOS ping6 has no wait flag; the timeout below covers it
    elif MAC:
        cmd = ["ping", "-c", "1", "-W", str(TIMEOUT_MS), ip]   # macOS -W is in milliseconds
    else:
        cmd = ["ping", "-c", "1", "-W", str(max(1, TIMEOUT_MS // 1000)), ip]
    try:
        out = run(cmd, timeout=TIMEOUT_MS / 1000 + 2)
    except subprocess.TimeoutExpired:
        return None
    # a reply line names the target and has time=12ms / time=12.3 ms / time<1ms in any language
    for line in out.splitlines():
        m = re.search(r"[=<]\s?(\d+(?:\.\d+)?)\s?ms", line)
        if m and ip in line:
            return max(0, round(float(m.group(1))))
    return None


def tcp_ping(ip, port):
    # handshake time - works for servers that block normal ping
    t0 = time.perf_counter()
    try:
        socket.create_connection((ip, port), timeout=TIMEOUT_MS / 1000).close()
    except Exception:
        return None
    return max(1, round((time.perf_counter() - t0) * 1000))


def probe(ip, port):
    try:
        ms = icmp_ping(ip)
        if ms is None and port:
            ms = tcp_ping(ip, port)
        return ms
    except Exception:
        return None


def ping_loop():
    while True:
        t0 = time.time()
        with lock:
            jobs = [(t, min(t["ports"], key=lambda p: (p != 443, p))) for t in targets.values()]
        if router["ip"]:
            jobs.append((router, 0))
        results = list(pool.map(lambda j: probe(j[0]["ip"], j[1]), jobs))
        stamp = round(t0 * 1000)
        with lock:
            for (t, _), ms in zip(jobs, results):
                t["hist"].append([stamp, ms])
                del t["hist"][:-HISTORY]
        time.sleep(max(0.2, INTERVAL - (time.time() - t0)))


def find_code(text):
    # earliest airport code / city word appearing in a hostname
    text = text.lower()
    hits = [(text.find(c), -len(c), c) for c in AIRPORTS if c in text]
    return min(hits)[2] if hits else None


def reverse_name(ip):
    try:
        return socket.gethostbyaddr(ip)[0]
    except Exception:
        return ""


def geo_loop():
    # locate servers and route hops: ip-api.com batch + city code in the router/server name
    while True:
        with lock:
            batch = list(pending_geo)[:100]
        if batch:
            names = dict(zip(batch, pool.map(reverse_name, batch)))
            found = {}
            try:
                req = urllib.request.Request("http://ip-api.com/batch?fields=status,lat,lon,city,country,org,as,query",
                                             data=json.dumps(batch).encode(), headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=10) as r:
                    found = {g["query"]: g for g in json.load(r) if g.get("status") == "success"}
            except Exception as e:
                print("geolocation failed:", e)
            with lock:
                for ip in batch:
                    pending_geo.discard(ip)
                    g, name = found.get(ip), names.get(ip, "")
                    geo = {"org": g.get("org") or g.get("as", ""), "lat": g["lat"], "lon": g["lon"],
                           "city": g["city"], "country": g["country"], "src": "ip lookup"} if g else {"org": "", "src": "unknown"}
                    code = find_code(".".join(name.split(".")[:-2])) if name else None   # skip the domain itself
                    if code:
                        lat, lon, city, country = AIRPORTS[code]
                        geo.update(lat=lat, lon=lon, city=city, country=country, src="server name")
                    geo["host"] = name
                    ipgeo[ip] = geo
        time.sleep(4.5)   # ip-api allows 15 batch calls per minute


def parse_trace(out, ip):
    # one line per hop: number, then the router address and reply times in either order
    hops = []
    for line in out.splitlines():
        m = re.match(r"\s*(\d+)\s+(.*)$", line)
        if not m:
            continue
        rest = m.group(2)
        addrs = [a for a in re.findall(r"[0-9a-fA-F:.]+", rest)
                 if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", a) or (a.count(":") >= 2 and re.search(r"[0-9a-fA-F]", a))]
        times = [0 if t == "<1" else round(float(t)) for t in re.findall(r"(<1|\d+(?:\.\d+)?)\s?ms", rest)]
        if addrs and times and addrs[0] != ip and is_public(addrs[0]):
            hops.append({"ip": addrs[0], "ms": min(times)})
    return hops


def trace(ip):
    # real path: traceroute hops (public routers only) with their best reply time
    if WINDOWS:
        cmd = ["tracert", "-d", "-h", "20", "-w", "400", ip]
    else:
        cmd = ["traceroute6" if ":" in ip else "traceroute", "-n", "-m", "20", "-w", "1", "-q", "2", ip]
    try:
        out = run(cmd, timeout=90)
    except Exception:
        out = ""
    hops = parse_trace(out, ip)
    with lock:
        if ip in targets:
            targets[ip]["route"] = hops
        for h in hops:
            if h["ip"] not in ipgeo:
                pending_geo.add(h["ip"])


# ---------- satellite textures (NASA GIBS) and star catalogue, cached on disk ----------
TEX_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "textures")
GIBS = "https://gibs.earthdata.nasa.gov/wms/epsg4326/best/wms.cgi?SERVICE=WMS&VERSION=1.3.0&REQUEST=GetMap&CRS=EPSG:4326"
STARS_URL = "https://cdn.jsdelivr.net/npm/d3-celestial@0.7.35/data/stars.6.json"
manifest = {}
texture_wake = threading.Event()


def gibs_get(layer, bbox, w, h, path, when=None):
    # bbox = (west, south, east, north); WMS 1.3.0 EPSG:4326 wants lat,lon order
    if os.path.exists(path):
        return True
    url = "%s&LAYERS=%s&FORMAT=image/jpeg&BBOX=%s,%s,%s,%s&WIDTH=%d&HEIGHT=%d" % (GIBS, layer, bbox[1], bbox[0], bbox[3], bbox[2], w, h)
    if when:
        url += "&TIME=" + when
    try:
        with urllib.request.urlopen(url, timeout=180) as r:
            data = r.read()
        if not data.startswith(b"\xff\xd8"):
            print("GIBS returned no image for", layer)
            return False
        with open(path + ".part", "wb") as f:
            f.write(data)
        os.replace(path + ".part", path)
        return True
    except Exception as e:
        print("texture download failed:", layer, e)
        return False


def texture_loop():
    os.makedirs(TEX_DIR, exist_ok=True)
    world = (-180, -90, 180, 90)
    while True:
        me = find_location()
        lat, lon = me["lat"], me["lon"]
        region = (round(lon - 20), round(lat - 15), round(lon + 20), round(lat + 15))   # sharp close-up around you
        # yesterday (UTC) is the newest complete day of satellite passes
        day = time.strftime("%Y-%m-%d", time.gmtime(time.time() - 86400))
        tex = os.path.join(TEX_DIR, "%s")
        ok = {
            "base": gibs_get("BlueMarble_ShadedRelief_Bathymetry", world, 4096, 2048, tex % "base.jpg"),
            "night": gibs_get("VIIRS_Black_Marble", world, 4096, 2048, tex % "night.jpg", "2016-01-01"),
            "day": gibs_get("VIIRS_NOAA20_CorrectedReflectance_TrueColor", world, 4096, 2048, tex % ("day_%s.jpg" % day), day),
            "rbase": gibs_get("BlueMarble_ShadedRelief_Bathymetry", region, 4096, 3072, tex % ("rbase_%d_%d.jpg" % region[:2])),
            "rnight": gibs_get("VIIRS_Black_Marble", region, 4096, 3072, tex % ("rnight_%d_%d.jpg" % region[:2]), "2016-01-01"),
            "rday": gibs_get("VIIRS_NOAA20_CorrectedReflectance_TrueColor", region, 4096, 3072,
                             tex % ("rday_%d_%d_%s.jpg" % (region[0], region[1], day)), day),
        }
        stars = os.path.join(TEX_DIR, "stars.json")
        if not os.path.exists(stars):
            try:
                with urllib.request.urlopen(STARS_URL, timeout=60) as r:
                    open(stars, "wb").write(r.read())
            except Exception as e:
                print("star catalogue download failed:", e)
        # drop old daily images
        for f in os.listdir(TEX_DIR):
            if f.startswith(("day_", "rday_")) and day not in f:
                os.remove(os.path.join(TEX_DIR, f))
        with lock:
            manifest.clear()
            manifest.update({"date": day, "region": region, "stars": os.path.exists(stars),
                             "files": {k: v for k, v in {
                                 "base": "base.jpg", "night": "night.jpg", "day": "day_%s.jpg" % day,
                                 "rbase": "rbase_%d_%d.jpg" % region[:2], "rnight": "rnight_%d_%d.jpg" % region[:2],
                                 "rday": "rday_%d_%d_%s.jpg" % (region[0], region[1], day)}.items() if ok[k]}})
        texture_wake.wait(3 * 3600)   # check for a new day every 3 hours, or sooner if you moved
        texture_wake.clear()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        # only the dashboard page itself can send JSON here (other sites would need a CORS preflight we never answer)
        if self.path != "/location" or self.headers.get("Content-Type") != "application/json":
            self.send_error(404)
            return
        try:
            d = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 1000)))
            if d.get("reset"):
                # forget the saved spot; device location (or the IP lookup) takes over again
                global MY_LOCATION
                with lock:
                    MY_LOCATION = None
                    SETTINGS.pop("location", None)
                    with open(SETTINGS_PATH, "w", encoding="utf-8") as f:
                        json.dump(SETTINGS, f, indent=2)
                texture_wake.set()
                self.send_response(204)
                self.end_headers()
                return
            lat, lon, acc = float(d["lat"]), float(d["lon"]), float(d.get("acc", 0))
            if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError
        except Exception:
            self.send_error(400)
            return
        with lock:
            save_device_location(lat, lon, acc, "manual" if d.get("manual") else "device")
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        if self.path.startswith("/tex/"):
            name = os.path.basename(self.path.split("?")[0])
            if name == "manifest.json":
                with lock:
                    body = json.dumps(manifest).encode()
                ctype = "application/json"
            else:
                path = os.path.join(TEX_DIR, name)
                if not os.path.isfile(path):
                    self.send_error(404)
                    return
                body = open(path, "rb").read()
                ctype = "application/json" if name.endswith(".json") else "image/jpeg"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "max-age=86400" if name != "manifest.json" else "no-store")
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/version"):
            # the page reloads itself when this changes, so wallpapers pick up new versions
            body = str(os.path.getmtime(HTML_PATH)).encode()
            ctype = "text/plain"
        elif self.path.startswith("/data"):
            now = time.time()
            with lock:
                out = {"me": MY_LOCATION, "router": router,
                       "targets": [{"ip": t["ip"], "host": (ipgeo.get(t["ip"]) or {}).get("host", ""), "procs": sorted(t["procs"]),
                                    "ports": sorted(t["ports"]), "active": now - t["seen"] < SCAN_EVERY * 2 + 1,
                                    "hist": t["hist"][-40:], "geo": ipgeo.get(t["ip"]),
                                    "route": None if t["route"] is None else [dict(h, geo=ipgeo.get(h["ip"])) for h in t["route"]]}
                                   for t in targets.values()]}
                body = json.dumps(out).encode()
            ctype = "application/json"
        else:
            with open(HTML_PATH, "rb") as f:
                body = f.read()
            ctype = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    router["ip"] = find_gateway()
    for fn in (scan_loop, ping_loop, geo_loop, texture_loop):
        threading.Thread(target=fn, daemon=True).start()
    url = "http://localhost:%d" % PORT
    print("Ping dashboard running at", url, "(Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:   # wallpaper / autostart mode runs silently
        webbrowser.open(url)
    try:
        HTTPServer.allow_reuse_address = False  # Windows would let a 2nd copy share the port
        HTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
    except KeyboardInterrupt:
        pass
