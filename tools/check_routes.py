"""Check routes.json: calls all 4 routes once (4 Pro requests, counted in the budget),
prints times, and writes routes_map.html so you can see each route stays on its roadway.

    python tools/check_routes.py
"""
import json
import os
import sys
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from gsp.config import Config  # noqa: E402
from gsp.routes_api import DIRECTIONS, ROADWAYS, compute_route, decode_polyline, load_routes  # noqa: E402
from gsp.store import Store  # noqa: E402

COLORS = {"locals": "#1565c0", "express": "#c62828"}


def main():
    cfg = Config.from_env()
    if not cfg.google_api_key:
        sys.exit("Set GOOGLE_MAPS_API_KEY first.")
    routes = load_routes(cfg.routes_file)
    now = datetime.now(timezone.utc)
    Store(cfg.db_path).record_calls(now, now.astimezone(ZoneInfo(cfg.timezone)).date(), 4, source="tool")

    layers = []
    for d in DIRECTIONS:
        for r in ROADWAYS:
            res = compute_route(routes[d][r], cfg.google_api_key, cfg.api_timeout_s)
            print(f"{d:9} {r:8} live {res.duration_s/60:5.1f} min   no-traffic {res.static_s/60:5.1f} min"
                  f"   {res.distance_m/1609:5.1f} mi")
            layers.append({"name": f"{d} {r}", "color": COLORS[r], "points": decode_polyline(res.polyline)})

    with open("routes_map.html", "w") as f:
        f.write(MAP_HTML.replace("__LAYERS__", json.dumps(layers)))
    print("Wrote routes_map.html. Zoom in where the roadways split: blue = locals, red = express.")


MAP_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>GSP routes</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>html,body,#m{height:100%;margin:0}</style></head><body><div id="m"></div><script>
const layers = __LAYERS__;
const map = L.map('m');
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {maxZoom: 19,
  attribution: '&copy; OpenStreetMap'}).addTo(map);
const groups = {}; let bounds;
for (const l of layers) {
  const line = L.polyline(l.points, {color: l.color, weight: 4, opacity: 0.8});
  groups[l.name] = line.addTo(map);
  bounds = bounds ? bounds.extend(line.getBounds()) : line.getBounds();
}
L.control.layers(null, groups, {collapsed: false}).addTo(map);
map.fitBounds(bounds);
</script></body></html>"""

if __name__ == "__main__":
    main()
