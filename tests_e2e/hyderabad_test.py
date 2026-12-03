"""
Hyderabad location test (Playwright + Chrome): a user at Kukatpally, Hyderabad.

Checks that the app (1) follows the real device position, (2) names the area, (3) searches places in India
ranked around the user - never searching the "My location" label, (4) shows the Hyderabad heatmap /
prediction (or the honest "preparing" state) instead of "outside Bengaluru", and (5) names tapped points.

External services are mocked because this sandbox has no internet:
  * MapTiler tiles + forward geocoding  -> intercepted in the browser (requests are recorded and checked)
  * reverse geocoding (server side)     -> AURA_REVERSE_GEOCODER_URL points to tests_e2e/mock_services.py
  * OpenStreetMap Overpass (server side) -> AURA_OVERPASS_URL points to the same mock
Run the server from a THROWAWAY COPY of the project so mock data never lands in your real folders.

Usage: python tests_e2e/hyderabad_test.py [base_url]
"""
import io
import json
import math
import re
import sys
import time
import urllib.request
import uuid
from pathlib import Path

from PIL import Image
from playwright.sync_api import expect, sync_playwright

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000").rstrip("/")
SHOTS = Path(__file__).parent / "screenshots"
SHOTS.mkdir(exist_ok=True)
KUKATPALLY = {"latitude": 17.4930, "longitude": 78.3980, "accuracy": 82}
results = []


def api(path, body=None, tok=None, method=None):
    h = {"Content-Type": "application/json"}
    if tok:
        h["Authorization"] = "Bearer " + tok
    r = urllib.request.Request(BASE + "/api" + path, data=json.dumps(body).encode() if body is not None else None, headers=h, method=method)
    return json.load(urllib.request.urlopen(r))


def check(name, fn):
    try:
        fn(); results.append((name, "PASS", "")); print("PASS ", name)
    except Exception as e:  # noqa: BLE001
        results.append((name, "FAIL", str(e).splitlines()[0][:220])); print("FAIL ", name, "->", str(e).splitlines()[0][:300])


def png():
    b = io.BytesIO(); Image.new("RGB", (256, 256), (240, 236, 232)).save(b, "PNG"); return b.getvalue()


def tile_xy(lat, lon, z):
    n = 2 ** z
    return int((lon + 180) / 360 * n), int((1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n)


AMEERPET = {"features": [
    {"center": [78.4482, 17.4375], "text": "Ameerpet", "place_name": "Ameerpet, Hyderabad, Telangana, India"},
    {"center": [78.4410, 17.4360], "text": "Ameerpet Metro Station", "place_name": "Ameerpet Metro Station, Hyderabad, Telangana, India"},
]}


def main():
    tok = api("/auth/register", {"name": "Madhu Test", "email": f"hyd{uuid.uuid4().hex[:6]}@example.com", "password": "Secret123"})["token"]
    api("/me/settings", {"onboarding_done": True, "location_consent": True, "risk_alerts_enabled": False}, tok, "PATCH")
    api("/contacts", {"name": "Asha", "phone": "+91 9000000001"}, tok)

    with sync_playwright() as p:
        b = p.chromium.launch(channel="chrome", headless=True)
        c = b.new_context(viewport={"width": 1440, "height": 900}, geolocation=KUKATPALLY, permissions=["geolocation"])
        c.add_init_script(f"localStorage.setItem('aura_token','{tok}')")
        tiles, fwd = [], []

        def maptiler(route):
            u = route.request.url
            if "/geocoding/" in u:
                fwd.append(u)
                return route.fulfill(status=200, content_type="application/json", body=json.dumps(AMEERPET),
                                     headers={"Access-Control-Allow-Origin": "*"})
            tiles.append(u)
            route.fulfill(status=200, content_type="image/png", body=png(), headers={"Access-Control-Allow-Origin": "*"})
        c.route(re.compile(r"api\.maptiler\.com"), maptiler)
        page = c.new_page()
        page.set_default_timeout(15000)

        # ---------------------------------------------------------------- dashboard
        def dashboard_area():
            page.goto(f"{BASE}/")
            expect(page.get_by_test_id("current-area")).to_contain_text("KPHB Colony, Hyderabad", timeout=20000)
            expect(page.get_by_text("You're in KPHB Colony, Hyderabad")).to_be_visible()
            expect(page.locator("header").get_by_text(re.compile(r"KPHB Colony, Hyderabad · GPS ±82 m"))).to_be_visible()
            expect(page.get_by_text("outside the area covered by the dataset (Bengaluru)")).to_have_count(0)
        check("Dashboard names the area (KPHB Colony, Hyderabad) and shows GPS accuracy", dashboard_area)

        def dashboard_prediction():
            # Hyderabad data is prepared on first run (~2 min). Wait for the prediction; meanwhile the honest state shows.
            deadline = time.time() + 480
            saw_preparing = False
            while time.time() < deadline:
                if page.get_by_text(re.compile(r"AI prediction for Hyderabad")).count():
                    break
                if page.get_by_text(re.compile("Preparing Hyderabad risk data")).count():
                    saw_preparing = True
                page.wait_for_timeout(3000)
            expect(page.get_by_text(re.compile(r"AI prediction for Hyderabad"))).to_be_visible(timeout=5000)
            expect(page.get_by_text(re.compile("SYNTHETIC demonstration incident data"))).to_be_visible()
            page.screenshot(path=str(SHOTS / "hyd_01_dashboard.png"))
            print("      (preparing state was shown first)" if saw_preparing else "      (data was already prepared)")
        check("Dashboard shows a Hyderabad prediction (after the honest 'preparing' state), labelled synthetic", dashboard_prediction)

        # ---------------------------------------------------------------- journey: from / to search
        def journey_search():
            page.locator("aside").get_by_role("link", name="Safe Journey", exact=True).click()
            frm = page.get_by_label("Starting point")
            expect(frm).to_have_value(re.compile(r"My location · KPHB Colony, Hyderabad"), timeout=15000)
            n_before = len(fwd)
            frm.click()
            expect(page.get_by_role("button", name="Use my current location").first).to_be_visible()
            page.wait_for_timeout(1200)
            assert len(fwd) == n_before, f"the 'My location' label was sent as a search: {fwd[n_before:]}"
            page.keyboard.press("Escape")
            to = page.get_by_label("Where are you going? (area, street, landmark)")
            to.fill("Ameerpet")
            expect(page.get_by_role("button", name=re.compile("Ameerpet Hyderabad, Telangana, India"))).to_be_visible()
            u = fwd[-1]
            assert "country=in" in u and "proximity=78.39800%2C17.49300" in u, u
            expect(page.get_by_text(re.compile(r"^7\.\d km$")).first).to_be_visible()          # distance from Kukatpally
            page.get_by_role("button", name=re.compile("^Ameerpet Hyderabad")).first.click()
            expect(to).to_have_value("Ameerpet")
            page.screenshot(path=str(SHOTS / "hyd_02_journey_search.png"))
        check("Journey: 'My location · area' is used, never searched; search is India-only, near you, with distances", journey_search)

        def map_centred_on_user():
            z13 = [t for t in tiles if "/13/" in t or "/14/" in t or "/15/" in t or "/16/" in t]
            assert z13, f"no street-level tiles requested ({len(tiles)} tiles)"
            want = {}
            for t in z13:
                m = re.search(r"/(\d+)/(\d+)/(\d+)\.png", t)
                z, x, y = map(int, m.groups())
                want.setdefault(z, set()).add((x, y))
            z = max(want)
            assert tile_xy(KUKATPALLY["latitude"], KUKATPALLY["longitude"], z) in want[z], "the map is not showing Kukatpally"
            expect(page.get_by_role("button", name="Your location").first).to_be_visible()
        check("Map tiles cover Kukatpally and the 'Your location' marker is on screen", map_centred_on_user)

        # ---------------------------------------------------------------- risk map
        def risk_map():
            page.locator("aside").get_by_role("link", name="Risk Intelligence", exact=True).click()
            expect(page.get_by_text(re.compile(r"Showing Hyderabad\."))).to_be_visible(timeout=30000)
            page.get_by_role("button", name="Assess my location").click()
            expect(page.get_by_text(re.compile(r"My location · KPHB Colony, Hyderabad"))).to_be_visible(timeout=15000)
            m = page.locator(".leaflet-container").first.bounding_box()
            page.mouse.click(m["x"] + m["width"] * 0.62, m["y"] + m["height"] * 0.62)        # tap somewhere else
            expect(page.locator("aside .card-title").first).to_contain_text("Hyderabad", timeout=15000)
            page.screenshot(path=str(SHOTS / "hyd_03_risk_map.png"))
        check("Risk map: Hyderabad heatmap; my location and tapped points are named", risk_map)

        def recenter_button():
            page.get_by_role("button", name="Centre map on my location").first.click()
            page.wait_for_timeout(1200)
        check("'My location' map button works", recenter_button)
        b.close()

    print("\n==== SUMMARY ====")
    for r in results:
        print(f"{r[1]:5} {r[0]}  {r[2]}")
    print(f"{sum(r[1] == 'PASS' for r in results)}/{len(results)} Hyderabad checks passed")
    return 0 if all(r[1] == "PASS" for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
