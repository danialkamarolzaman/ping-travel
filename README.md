# Ping Travel

A live map of where your internet traffic actually goes. It finds the servers your computer (Windows or macOS) is connected to right now, pings them, traces the real route through each router city and animates every ping on a 3D Earth, using real NASA satellite imagery, the true day/night line and the real sky behind it.

Everything is measured from **your own PC and connection**, so each person who runs it sees their own servers, routes and ping times.

## What it shows

- **Live connections:** every server your computer has an open TCP connection to, grouped and coloured by the app using it (refreshed every 5 s). New connections appear automatically, and closed ones fade out.
- **Ping:** a normal ping every 3 s, falling back to TCP handshake time for servers that block ping.
- **Real route:** `tracert` (Windows) or `traceroute` (macOS) to each server. Router cities come from the router's own name (airport or city codes) or an IP lookup. Any hop a packet couldn't physically reach in its measured time is dropped, because light in fibre covers about 200 km per ms.
- **Server location:** taken from the server's own name, or from an IP lookup if that fits the ping time, or from the last router on the route. Otherwise it is shown as *unknown*. Anycast servers that claim to be in the USA but answer in 20 ms are not placed in the USA.
- **Earth:** NASA VIIRS true-colour imagery from yesterday (real clouds), a sharper close-up around your location, and NASA Black Marble city lights on the night side.
- **Day/night and sky:** the Sun's position is calculated for the current time. Stars, the Moon and the planets (Mercury to Saturn) are shown at their real positions and move as the Earth turns.

## Requirements

- Windows 10/11 or macOS
- Python 3.9+ (standard library only, no `pip install` needed)
- An internet connection. The page loads D3 from a CDN, and the satellite images download on first run (about 15 MB).

## Run it

```
python ping_dashboard.py        # Windows
python3 ping_dashboard.py       # macOS
```

It opens `http://localhost:8799` in your browser. Use `--no-browser` to run it silently.

## Getting your location right

The wallpaper can't ask for your location itself, so you set it once in a normal browser and the script saves it in `settings.json`. Without this it falls back to an IP lookup, which only knows your internet provider's city (often 100+ km off).

### Option A: right-click your spot (easiest, works everywhere)

1. Start the script and open `http://localhost:8799` in a normal browser (not the wallpaper).
2. Scroll to zoom in on your area. At whole-Earth zoom one pixel is about 12 km.
3. **Right-click exactly where you are.** The panel shows *location you picked on the map*.
4. The wallpaper re-centres on it within a few seconds.

A spot you pick stays until you pick another one, or click **use device location instead** in the panel.

### Option B: use your device location (Wi-Fi based, follows you when you travel)

**macOS**
1. Open **System Settings → Privacy & Security → Location Services** and turn it on.
2. In the same list, turn it on for your browser (Safari or Google Chrome).
3. Open `http://localhost:8799` in that browser and click **Allow** when it asks for your location.
   - Safari: if it doesn't ask, open **Safari → Settings → Websites → Location → localhost → Allow**.
   - Chrome: click the icon at the left of the address bar → **Location → Allow**, then reload.
4. The panel shows *your device location (±… m)*. The wallpaper uses it from then on.

**Windows**
1. Open **Settings → Privacy & security → Location** and turn on **Location services** and **Let desktop apps access your location**.
2. Open `http://localhost:8799` in Chrome or Edge and click **Allow** when it asks.
3. The panel shows *your device location (±… m)*. The wallpaper uses it from then on.

Device fixes rougher than 1 km (for example with Wi-Fi off) are ignored, so they can't overwrite a better saved location.

## Settings (optional)

Copy `settings.example.json` to `settings.json` and edit it:

```json
{
  "port": 8799,
  "location": {"lat": 51.5072, "lon": -0.1276, "city": "London", "country": "UK"}
}
```

- **location:** saved here for you by the steps in *Getting your location right*. You can also type it in by hand.
- **port:** change it if 8799 is already used on your PC.

`settings.json` is in `.gitignore`, so your location is never committed.

## Use it as a live wallpaper

### Windows

1. Install [Lively Wallpaper](https://github.com/rocksdanister/lively) (free and open source, also in the Microsoft Store).
2. Start the script with the desktop: put a shortcut to `pythonw.exe "path\to\ping_dashboard.py" --no-browser` in `shell:startup`.
3. In Lively, click **+**, choose **the file** `wallpaper.html` from this folder (not the URL) and set it as your wallpaper. The file waits until the script is running, then opens the dashboard. A URL wallpaper loaded before the script starts (for example at login) stays blank until you re-select it.

Wallpaper mode moves the panel to the right, away from desktop icons. To drag or zoom the globe, set Lively's **Wallpaper input** to *Mouse*.

### macOS

1. Install [Plash](https://sindresorhus.com/plash) (free, Mac App Store). It shows a website as your desktop wallpaper.
2. Start the script at login with a LaunchAgent. Save this as `~/Library/LaunchAgents/com.pingtravel.plist` (fix the path), then run `launchctl load ~/Library/LaunchAgents/com.pingtravel.plist`:

   ```xml
   <?xml version="1.0" encoding="UTF-8"?>
   <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
   <plist version="1.0"><dict>
     <key>Label</key><string>com.pingtravel</string>
     <key>ProgramArguments</key>
     <array><string>/usr/bin/python3</string><string>/path/to/ping_dashboard.py</string><string>--no-browser</string></array>
     <key>RunAtLoad</key><true/>
     <key>KeepAlive</key><true/>
   </dict></plist>
   ```
3. In Plash, add `wallpaper.html` from this folder as a local website (`file:///path/to/wallpaper.html`). It waits for the script to start, then opens the dashboard.

To drag the globe, use Plash's *Browsing Mode*.

### Platform notes

- **macOS** uses `lsof`, which only lists your own apps' connections. System services show up only if you run the script with `sudo`.
- **Windows** works in any display language. Connection states fall back to PowerShell when `netstat` output is translated.

## Privacy

The dashboard runs only on your PC (`127.0.0.1`), but it does contact a few outside services:

- **ip-api.com** (free tier, over HTTP) receives the public IP addresses of the servers you connect to and of routers on the way, to look up their locations. It also sees your own public IP.
- **NASA GIBS** and **jsDelivr** serve the images, star catalogue and D3 library.
- Your location (device or picked on the map) is saved only in `settings.json` on your own computer and is never sent anywhere else.

## Credits

- Satellite imagery: NASA EOSDIS GIBS: VIIRS Corrected Reflectance, Blue Marble, Black Marble.
- Star catalogue: [d3-celestial](https://github.com/ofrohn/d3-celestial) (BSD-3-Clause).
- Planet positions: JPL approximate Keplerian elements (Standish).
- Geolocation: [ip-api.com](https://ip-api.com) (free for non-commercial use).
- Map rendering: [D3](https://d3js.org) and topojson-client.
