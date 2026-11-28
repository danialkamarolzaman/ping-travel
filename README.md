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

## Settings (optional)

Copy `settings.example.json` to `settings.json` and edit it:

```json
{
  "port": 8799,
  "location": {"lat": 51.5072, "lon": -0.1276, "city": "London", "country": "UK"}
}
```

- **location:** your real location. You normally don't need to set it: open `http://localhost:8799` in a normal browser once and allow location access. The page saves your device location here, and the wallpaper (which can't ask for location) uses it from then on. Without either, it uses an IP lookup, which usually only gives your internet provider's city.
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
- Your device location (if you allow it in the browser) stays in the page and is not sent anywhere.

## Credits

- Satellite imagery: NASA EOSDIS GIBS: VIIRS Corrected Reflectance, Blue Marble, Black Marble.
- Star catalogue: [d3-celestial](https://github.com/ofrohn/d3-celestial) (BSD-3-Clause).
- Planet positions: JPL approximate Keplerian elements (Standish).
- Geolocation: [ip-api.com](https://ip-api.com) (free for non-commercial use).
- Map rendering: [D3](https://d3js.org) and topojson-client.
