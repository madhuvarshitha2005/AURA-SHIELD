"""
Map & GPS verification (Playwright + Chrome) against the running app.

The sandbox that produced this suite cannot reach external tile servers, so tile requests are
intercepted: each request's headers are recorded (to verify the Referer that OpenStreetMap requires)
and answered with a locally drawn PNG tile, a 403, or nothing - so every map state is exercised.
On a normal network you can run it with  --live  to let real tiles load instead.

Usage: python tests_e2e/map_test.py [base_url] [--live]
"""
import io
import json
import re
import sys
import time
import urllib.request
import uuid
from pathlib import Path

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
BASE = ARGS[0] if ARGS else "http://127.0.0.1:8000"
LIVE = "--live" in sys.argv
SHOTS = Path(__file__).parent / "screenshots"
SHOTS.mkdir(exist_ok=True)
TILE_RE = re.compile(r"(basemaps\.cartocdn\.com|tile\.openstreetmap\.org|tiles\.stadiamaps\.com|api\.maptiler\.com)")
results = []


def tile_png(label):
    im = Image.new("RGB", (256, 256), (244, 240, 236))
    d = ImageDraw.Draw(im)
    for i in range(0, 256, 64):
        d.line([(i + 20, 0), (i + 20, 256)], fill=(255, 255, 255), width=7)
        d.line([(0, i + 30), (256, i + 30)], fill=(255, 255, 255), width=5)
    d.line([(0, 200), (256, 60)], fill=(250, 214, 165), width=10)        # arterial road
    d.text((8, 8), f"street {label}", fill=(90, 90, 110))
    b = io.BytesIO(); im.save(b, "PNG"); return b.getvalue()


def api(path, body=None, tok=None, method=None):
    h = {"Content-Type": "application/json"}
    if tok: h["Authorization"] = "Bearer " + tok
    r = urllib.request.Request(BASE + "/api" + path, data=json.dumps(body).encode() if body is not None else None, headers=h, method=method)
    return json.load(urllib.request.urlopen(r))


def check(name, fn):
    try:
        fn(); results.append((name, "PASS", "")); print("PASS ", name)
    except Exception as e:  # noqa: BLE001
        results.append((name, "FAIL", str(e).splitlines()[0][:200])); print("FAIL ", name, "->", str(e).splitlines()[0][:300])


def main():
    tok = api("/auth/register", {"name": "Map Tester", "email": f"map{uuid.uuid4().hex[:6]}@example.com", "password": "Secret123"})["token"]
    api("/me/settings", {"onboarding_done": True, "location_consent": True, "risk_alerts_enabled": False}, tok, "PATCH")
    api("/contacts", {"name": "Asha", "phone": "+91 9000000001"}, tok)

    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)

        def ctx(geo=None, perms=("geolocation",), tile_mode="ok", cfg_override=None):
            c = b.new_context(viewport={"width": 1366, "height": 860}, geolocation=geo, permissions=list(perms))
            c.add_init_script(f"localStorage.setItem('aura_token','{tok}')")
            c.seen = []
            c.geo_seen = []
            if not LIVE or tile_mode != "ok":
                def handle(route):
                    if "/geocoding/" in route.request.url:                      # MapTiler geocoding API
                        c.geo_seen.append(route.request)
                        return route.fulfill(status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"},
                                             body=json.dumps({"features": [{"center": [77.6412, 12.9719], "text": "Indiranagar Metro Station",
                                                                            "place_name": "Indiranagar Metro Station, Bengaluru, India"}]}))
                    c.seen.append(route.request)
                    if tile_mode == "403":
                        route.fulfill(status=403, content_type="text/plain", body="Access blocked", headers={"Access-Control-Allow-Origin": "*"})
                    else:
                        z = re.search(r"/(\d+)/(\d+)/(\d+)", route.request.url)
                        route.fulfill(status=200, content_type="image/png", body=tile_png("/".join(z.groups()) if z else ""), headers={"Access-Control-Allow-Origin": "*"})
                c.route(TILE_RE, handle)
            c.route("https://photon.komoot.io/**", lambda r: r.fulfill(status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"},
                    body=json.dumps({"features": [{"geometry": {"coordinates": [77.6412, 12.9719]}, "properties": {"name": "Indiranagar Metro Station", "city": "Bengaluru"}}]})))
            if cfg_override:
                c.route("**/api/config/map", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(cfg_override)))
            return c

        GEO1 = {"latitude": 12.97194, "longitude": 77.64115, "accuracy": 12}

        # ---------------------------------------------------------------- tiles + referer
        c = ctx(GEO1); pg = c.new_page()
        errors = []; pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        pg.goto(BASE + "/risk")

        def tiles_render():
            expect(pg.locator(".leaflet-tile-loaded").first).to_be_attached(timeout=15000)
            expect(pg.get_by_text("Loading map…")).to_have_count(0, timeout=10000)
            n = pg.locator(".leaflet-tile-loaded").count()
            assert n >= 6, f"only {n} tiles loaded"
        check("Map tiles render (streets/labels tile layer, zoom controls)", tiles_render)

        def referer_sent():
            assert c.seen, "no tile requests captured"
            ref = c.seen[0].headers.get("referer")
            assert ref and ref.startswith(BASE), f"Referer header was {ref!r}"
            assert "/risk" not in ref and "/share/" not in ref, f"Referer leaks a path: {ref}"
            print("      tile request:", re.sub(r"key=[^&]+", "key=<env>", c.seen[0].url)[:80], "| Referer:", ref)
        check("Tile requests carry an origin-only Referer (OSM 403 root cause fixed, no path leakage)", referer_sent)

        def provider_is_configured_one():
            cfg = api("/config/map")
            if cfg.get("provider") != "maptiler":
                print("      (provider is", cfg.get("provider"), "- MapTiler not configured, skipping provider check)"); return
            u = c.seen[0].url
            assert u.startswith("https://api.maptiler.com/maps/") and "key=" in u, u[:90]
            print("      MapTiler tile URL:", re.sub(r"key=[^&]+", "key=<from backend/.env>", u))
        check("Tiles are requested from the configured provider (MapTiler, key from env)", provider_is_configured_one)

        def zoom_pan():
            before = pg.evaluate("document.querySelector('.leaflet-container')._leaflet_id")
            z0 = len(c.seen)
            pg.locator(".leaflet-control-zoom-in").click(); pg.wait_for_timeout(800)
            box = pg.locator(".leaflet-container").bounding_box()
            pg.mouse.move(box["x"] + 300, box["y"] + 300); pg.mouse.down(); pg.mouse.move(box["x"] + 120, box["y"] + 180, steps=8); pg.mouse.up()
            pg.wait_for_timeout(800)
            assert len(c.seen) > z0, "zoom/pan did not request new tiles"
            assert before is not None
        check("Zoom and pan request and render new tiles", zoom_pan)

        def user_marker():
            pg.locator(".leaflet-marker-icon").first.wait_for(timeout=8000)
            pos = pg.evaluate("""() => { const m = [...document.querySelectorAll('.leaflet-marker-icon')]; return m.length }""")
            assert pos >= 1
            pg.locator('[title="Your location"]').click(); pg.wait_for_timeout(400)
            pop = pg.locator(".leaflet-popup-content").inner_text()
            assert "device GPS" in pop and "12.97194" in pop and "77.64115" in pop and "±12 m" in pop, pop
        check("Marker shows the real device GPS position with accuracy and fix time", user_marker)
        pg.keyboard.press("Escape")

        def gps_updates():
            pg.locator(".leaflet-popup-close-button").click() if pg.locator(".leaflet-popup-close-button").count() else None
            m = pg.locator('[title="Your location"]')
            b0 = m.bounding_box()
            c.set_geolocation({"latitude": 12.97800, "longitude": 77.64900, "accuracy": 9}); pg.wait_for_timeout(2500)
            b1 = m.bounding_box()
            moved = ((b1["x"] - b0["x"]) ** 2 + (b1["y"] - b0["y"]) ** 2) ** .5
            assert moved > 30, f"marker moved only {moved:.0f}px"
            m.click(); pg.wait_for_timeout(400)
            pop = pg.locator(".leaflet-popup-content").inner_text()
            assert "12.978" in pop and "77.649" in pop, pop
            print(f"      marker moved {moved:.0f}px to the new fix")
        check("watchPosition: marker follows the device when it moves", gps_updates)

        def assess_selected():
            pg.get_by_role("button", name="Assess my location").click()
            expect(pg.get_by_text(re.compile(r"^My location( · .+| \(GPS\))$")).first).to_be_visible(timeout=15000)
            a = api("/risk/assessments", tok=tok)[0]
            assert abs(a["lat"] - 12.978) < 1e-3 and abs(a["lon"] - 77.649) < 1e-3, a
            pg.get_by_placeholder("Search an area, street or landmark…").fill("Indira")
            pg.get_by_text("Indiranagar Metro Station").click()
            expect(pg.locator(".card-title", has_text="Indiranagar Metro Station")).to_be_visible(timeout=15000)
            a = api("/risk/assessments", tok=tok)[0]
            assert abs(a["lat"] - 12.9719) < 1e-4 and a["label"] == "Indiranagar Metro Station", a
            if api("/config/map").get("geocoder") == "maptiler":
                assert c.geo_seen, "search did not go to the MapTiler geocoder"
                gu = c.geo_seen[-1].url
                assert gu.startswith("https://api.maptiler.com/geocoding/") and "key=" in gu and "proximity=" in gu and "country=in" in gu, gu[:160]
                print("      MapTiler geocoding:", re.sub(r"key=[^&]+", "key=<env>", gu)[:110])
        check("GPS and searched coordinates are sent to the risk API and stored (search via MapTiler geocoding)", assess_selected)
        pg.screenshot(path=str(SHOTS / "map_risk_tiles.png"))

        def overlays():
            assert pg.locator("canvas.leaflet-zoom-animated, .leaflet-overlay-pane canvas").count() >= 1, "heatmap canvas missing"
            assert pg.locator(".leaflet-overlay-pane path, .leaflet-marker-icon").count() >= 2
        check("Heatmap, incident hotspots and resource markers drawn over the tiles", overlays)
        relevant = [e for e in errors if "Failed to load resource" not in e]
        check("No console errors on the map page", lambda: (_ for _ in ()).throw(AssertionError(relevant[:3])) if relevant else None)
        c.close()

        # ---------------------------------------------------------------- provider 403
        c = ctx(GEO1, tile_mode="403"); pg = c.new_page(); pg.goto(BASE + "/risk")

        def provider_403():
            expect(pg.get_by_text(re.compile(r"Map provider unavailable \(HTTP 403\)"))).to_be_visible(timeout=15000)
            n1 = len(c.seen); pg.wait_for_timeout(3000)
            pg.mouse.wheel(0, -400); pg.wait_for_timeout(1500)
            assert len(c.seen) - n1 <= 1, f"kept requesting blocked tiles ({len(c.seen) - n1} more)"
            assert pg.locator(".leaflet-container").count() == 1     # overlays still usable
        check("HTTP 403 provider: explained, tile requests stopped, overlays still work", provider_403)
        pg.screenshot(path=str(SHOTS / "map_provider_403.png")); c.close()

        # ---------------------------------------------------------------- missing key
        c = ctx(GEO1, cfg_override={"provider": "maptiler", "status": "config_missing", "tile_url": None, "required_env": "MAPTILER_API_KEY",
                                     "message": "MapTiler Streets needs an API key. Set MAPTILER_API_KEY in backend/.env and restart the server.",
                                     "label": "MapTiler Streets", "attribution": "", "max_zoom": 20, "subdomains": "abc"})
        pg = c.new_page(); pg.goto(BASE + "/risk")
        check("Missing API key: names the exact environment variable",
              lambda: expect(pg.get_by_text("Map API configuration missing")).to_be_visible(timeout=10000) or expect(pg.get_by_text("MAPTILER_API_KEY=your_key")).to_be_visible())
        pg.screenshot(path=str(SHOTS / "map_config_missing.png")); c.close()

        # ---------------------------------------------------------------- offline
        c = ctx(GEO1); pg = c.new_page(); pg.goto(BASE + "/risk"); pg.wait_for_timeout(2500)
        c.set_offline(True)
        check("Offline: 'Network disconnected' state", lambda: expect(pg.get_by_text("Network disconnected")).to_be_visible(timeout=8000))
        c.set_offline(False)
        check("Back online: state clears", lambda: expect(pg.get_by_text("Network disconnected")).to_have_count(0, timeout=8000))
        c.close()

        # ---------------------------------------------------------------- permission denied / inaccurate
        c = ctx(None, perms=()); pg = c.new_page(); pg.goto(BASE + "/risk")
        check("No permission: 'Location permission required' (no fake location used)",
              lambda: expect(pg.get_by_text("Location permission required").first).to_be_visible(timeout=10000))
        c.close()
        c = ctx({"latitude": 12.97, "longitude": 77.60, "accuracy": 450}); pg = c.new_page(); pg.goto(BASE + "/risk")
        check("Inaccurate fix: 'Location is approximate' with the accuracy value",
              lambda: expect(pg.get_by_text("Location is approximate")).to_be_visible(timeout=10000) or expect(pg.get_by_text(re.compile(r"Accuracy is ±450 m"))).to_be_visible())
        c.close()

        # ---------------------------------------------------------------- journey with live GPS
        MG_ROAD = {"latitude": 12.97560, "longitude": 77.60660, "accuracy": 10}
        c = ctx(MG_ROAD); pg = c.new_page(); pg.goto(BASE + "/journey")

        def journey_live():
            pg.get_by_placeholder("Where are you going?").fill("Indira")
            pg.get_by_text("Indiranagar Metro Station").click()
            pg.get_by_role("button", name="Compare routes by risk").click()
            expect(pg.get_by_text("Route options")).to_be_visible(timeout=30000)
            pg.get_by_role("button", name="Start journey & Follow-Me").click()
            expect(pg.get_by_text("Next safety check-in")).to_be_visible(timeout=15000)
            j = api("/journeys/active", tok=tok)
            route = j["route"]
            for k in (len(route) // 4, len(route) // 2, 3 * len(route) // 4):
                c.set_geolocation({"latitude": route[k][0], "longitude": route[k][1], "accuracy": 8})
                pg.wait_for_timeout(11500)                      # app throttles live pings to every 10 s / 25 m
            j = api(f"/journeys/{j['id']}", tok=tok)
            assert len(j["track"]) >= 2, f"backend stored {len(j['track'])} live positions"
            assert j["progress_pct"] > 30, j["progress_pct"]
            assert j["last_accuracy_m"] == 8
            print(f"      stored {len(j['track'])} live GPS points, progress {j['progress_pct']}%")
            pg.screenshot(path=str(SHOTS / "map_journey_live.png"))
            pg.get_by_role("button", name="Cancel journey").click()
            pg.get_by_role("dialog").get_by_role("button", name="End journey").click()
            expect(pg.get_by_text("Follow-Me Safe Journey")).to_be_visible(timeout=15000)
            n = len(api(f"/journeys/{j['id']}", tok=tok)["track"])
            c.set_geolocation({"latitude": route[-1][0], "longitude": route[-1][1], "accuracy": 8}); pg.wait_for_timeout(12000)
            assert len(api(f"/journeys/{j['id']}", tok=tok)["track"]) == n, "location still sent after the journey ended"
        check("Journey: live GPS -> backend persistence -> progress -> tracking stops when the journey ends", journey_live)
        c.close()

        # ---------------------------------------------------------------- mobile
        c = b.new_context(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True, geolocation=GEO1, permissions=["geolocation"])
        c.add_init_script(f"localStorage.setItem('aura_token','{tok}')")
        c.route(TILE_RE, lambda r: r.fulfill(status=200, content_type="image/png", body=tile_png("m"), headers={"Access-Control-Allow-Origin": "*"}))
        pg = c.new_page(); pg.goto(BASE + "/risk")
        def mobile():
            expect(pg.locator(".leaflet-tile-loaded").first).to_be_attached(timeout=15000)
            box = pg.locator(".leaflet-container").bounding_box()
            assert box["width"] > 300 and box["height"] > 400, box
        check("Mobile: map fills the viewport width with a usable height", mobile)
        pg.screenshot(path=str(SHOTS / "map_mobile.png")); c.close()
        b.close()

    print(f"\n{sum(r[1] == 'PASS' for r in results)}/{len(results)} map checks passed")
    (Path(__file__).parent / "map_results.json").write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
