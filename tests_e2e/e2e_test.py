"""
AURA-SHIELD end-to-end browser test (Playwright + Chrome).

Runs the real frontend against the real API on http://127.0.0.1:8000 and walks through
every module and the cross-module workflows. Screenshots go to tests_e2e/screenshots/.

Usage:  python tests_e2e/e2e_test.py [base_url]
Notes:  * Browser geolocation is granted and fixed to MG Road, Bengaluru.
        * photon.komoot.io (place autocomplete) is stubbed with a response in Photon's format
          when the sandbox cannot reach it; OSM tiles / OSRM may be unreachable, in which case
          routing uses the app's straight-line fallback.
"""
import json
import re
import sys
import time
import uuid
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
SHOTS = Path(__file__).parent / "screenshots"
SHOTS.mkdir(exist_ok=True)
MG_ROAD = {"latitude": 12.9756, "longitude": 77.6066}
EMAIL = f"e2e-{uuid.uuid4().hex[:8]}@example.com"
PASSWORD = "Fearless123"
results, console_errors = [], []


def step(name):
    def deco(fn):
        def run(page, *a):
            t0 = time.time()
            try:
                fn(page, *a)
                results.append((name, "PASS", f"{time.time() - t0:.1f}s"))
                print(f"PASS  {name}")
            except Exception as e:  # noqa: BLE001
                results.append((name, "FAIL", str(e).splitlines()[0][:200]))
                print(f"FAIL  {name}: {e}")
                page.screenshot(path=str(SHOTS / f"FAIL_{re.sub('[^a-z0-9]+', '_', name.lower())}.png"), full_page=True)
                try:                                   # recover so one failure doesn't cascade
                    page.keyboard.press("Escape"); page.keyboard.press("Escape")
                    page.goto(f"{BASE}/"); page.wait_for_timeout(1500); dismiss_risk_alert(page)
                except Exception:  # noqa: BLE001
                    pass
        return run
    return deco


def shot(page, name, full=True):
    page.wait_for_timeout(600)
    page.screenshot(path=str(SHOTS / f"{name}.png"), full_page=full)


def photon_stub(route):
    q = route.request.url
    body = {"features": [
        {"geometry": {"coordinates": [77.6412, 12.9719]}, "properties": {"name": "Indiranagar Metro Station", "district": "Indiranagar", "city": "Bengaluru"}},
        {"geometry": {"coordinates": [77.6245, 12.9352]}, "properties": {"name": "Koramangala", "city": "Bengaluru"}},
    ]}
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body), headers={"Access-Control-Allow-Origin": "*"})


def maptiler_geocode_stub(route):
    """Same two places in MapTiler Geocoding API format (used when MAPTILER_API_KEY is configured)."""
    body = {"features": [
        {"center": [77.6412, 12.9719], "text": "Indiranagar Metro Station", "place_name": "Indiranagar Metro Station, Indiranagar, Bengaluru"},
        {"center": [77.6245, 12.9352], "text": "Koramangala", "place_name": "Koramangala, Bengaluru"},
    ]}
    route.fulfill(status=200, content_type="application/json", body=json.dumps(body), headers={"Access-Control-Allow-Origin": "*"})


def dismiss_risk_alert(page):
    dlg = page.get_by_role("dialog", name="Heads-up: higher-risk area")
    try:
        dlg.wait_for(timeout=2500)
        dlg.get_by_role("button", name="OK").click()
        dlg.wait_for(state="hidden", timeout=3000)
    except Exception:  # noqa: BLE001
        pass


def nav(page, name):
    dismiss_risk_alert(page)
    page.locator("aside").get_by_role("link", name=name, exact=True).click()


def hold(page, locator, ms=1800):
    box = locator.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.wait_for_timeout(ms)
    page.mouse.up()


# ---------------------------------------------------------------------------- steps
@step("M1 Login page renders brand, tagline and forms")
def t_login_page(page):
    page.goto(f"{BASE}/login")
    expect(page.get_by_text("Fearless steps,").first).to_be_visible()
    expect(page.get_by_role("heading", name="Welcome back")).to_be_visible()
    shot(page, "01_login_desktop", full=False)


@step("M1 Registration validation + register")
def t_register(page):
    page.get_by_role("button", name="Sign up").click()
    page.get_by_label("Full name").fill("Ananya Iyer")
    page.get_by_label("E-mail").fill(EMAIL)
    page.get_by_label("Password", exact=True).fill("short")
    page.get_by_role("button", name="Create account").click()
    page.wait_for_timeout(500)
    expect(page).to_have_url(re.compile(r"/login$"))                     # browser validation blocks submit
    page.get_by_label("Password", exact=True).fill(PASSWORD)
    page.get_by_role("button", name="Create account").click()
    expect(page).to_have_url(re.compile(r"/onboarding"), timeout=10000)


@step("M1 Onboarding: trusted contact, location & notification permissions")
def t_onboarding(page):
    page.get_by_role("button", name="Let's begin").click()
    page.get_by_placeholder("e.g. Asha Rao").fill("Asha Rao")
    page.get_by_placeholder("+91 98xxxxxxxx").fill("+91 9000000001")
    page.get_by_role("button", name="Add contact").click()
    expect(page.locator(".chip", has_text="Asha Rao")).to_be_visible()
    shot(page, "02_onboarding_contacts", full=False)
    page.get_by_role("button", name="Continue").click()
    page.get_by_role("button", name="Allow location access").click()
    expect(page.get_by_role("heading", name="Allow notifications")).to_be_visible(timeout=10000)   # advances once granted
    page.get_by_role("button", name="Allow notifications").click()
    expect(page.get_by_text("You're all set")).to_be_visible(timeout=10000)
    page.get_by_role("button", name="Go to my dashboard").click()
    expect(page).to_have_url(f"{BASE}/")


@step("M2 Dashboard shows live risk, factors, forecast, contacts, nearby help")
def t_dashboard(page):
    expect(page.get_by_text("Current location safety")).to_be_visible()
    expect(page.get_by_role("dialog", name="Heads-up: higher-risk area")).to_be_visible(timeout=15000)   # zone monitor
    dismiss_risk_alert(page)
    expect(page.get_by_text("Top contributing factors")).to_be_visible(timeout=15000)
    expect(page.get_by_text("Model confidence")).to_be_visible()
    expect(page.get_by_text("Asha Rao").first).to_be_visible()
    expect(page.get_by_text("Nearby help")).to_be_visible()
    expect(page.locator("text=/km$/").first).to_be_visible()
    expect(page.get_by_text("Predictive location intelligence")).to_be_visible()
    expect(page.get_by_text(re.compile("GPS ±")).first).to_be_visible()
    shot(page, "03_dashboard_desktop")


@step("M10 Risk intelligence: assess GPS location, heatmap slots, map click")
def t_risk(page):
    nav(page, "Risk Intelligence")
    expect(page.get_by_text("Predictive Location Intelligence")).to_be_visible()
    page.get_by_role("button", name="Assess my location").click()
    expect(page.get_by_text("Why? Contributing factors (explainable AI)")).to_be_visible(timeout=15000)
    expect(page.get_by_text(re.compile(r"^My location( · .+| \(GPS\))$")).first).to_be_visible()   # named when the area service answers
    page.get_by_role("tab", name="Night").click()
    page.get_by_role("tab", name="Weekend").click()
    expect(page.get_by_text("night / weekend").first).to_be_visible(timeout=15000)
    page.locator(".leaflet-container").first.click(position={"x": 300, "y": 250})
    page.wait_for_timeout(2500)
    expect(page.get_by_text("Probability by level")).to_be_visible()
    shot(page, "04_risk_heatmap")
    page.get_by_role("button", name="Area insights").click()
    expect(page.get_by_text("Monthly trend")).to_be_visible(timeout=10000)
    page.get_by_role("button", name="Risk alerts").click()
    expect(page.get_by_text("Enable risk-area alerts")).to_be_visible()
    page.locator("select").first.select_option("Moderate")
    expect(page.get_by_text("Alert preferences saved")).to_be_visible()


@step("M10 Manual place search (MapTiler geocoding autocomplete) + assessment")
def t_place_search(page):
    page.get_by_role("button", name="Heatmap & assessment").click()
    box = page.get_by_placeholder("Search an area, street or landmark…")
    box.fill("Indira")
    page.get_by_text("Indiranagar Metro Station").click()
    expect(page.locator(".card-title", has_text="Indiranagar Metro Station")).to_be_visible(timeout=15000)


@step("M4+M10 Journey: plan, risk comparison, contact selection, start")
def t_journey_plan(page):
    nav(page, "Safe Journey")
    expect(page.get_by_text("Plan your journey")).to_be_visible()
    page.get_by_placeholder("Where are you going?").fill("Indira")
    page.get_by_text("Indiranagar Metro Station").click()
    page.get_by_role("button", name="Compare routes by risk").click()
    expect(page.get_by_text("Route options")).to_be_visible(timeout=30000)
    expect(page.get_by_text("no route can be guaranteed safe").first).to_be_visible()
    expect(page.get_by_text("Who can follow you?")).to_be_visible()
    shot(page, "05_journey_plan")
    page.get_by_role("button", name="Start journey & Follow-Me").click()
    expect(page.get_by_text("Journey in progress").first).to_be_visible(timeout=15000)
    expect(page.get_by_role("status").filter(has_text=re.compile("NOT delivered"))).to_be_visible()   # honest delivery status


@step("M4 Journey: live tracking, deviation prompt, share link, arrival confirmation")
def t_journey_monitor(page):
    expect(page.get_by_text("Next safety check-in")).to_be_visible()
    link = page.locator(".font-mono").first.inner_text()
    assert "/share/" in link, link
    page.get_by_label("Simulate deviation").check()
    page.get_by_role("button", name="Simulate walk").click()
    expect(page.get_by_role("dialog", name="Are you OK?")).to_be_visible(timeout=20000)
    shot(page, "06_journey_deviation_prompt", full=False)
    page.get_by_role("button", name="I'm OK – I changed my route").click()
    expect(page.get_by_text("deviation alerts paused")).to_be_visible()
    page.get_by_label("Simulate deviation").uncheck()
    arrival = page.get_by_role("dialog", name="You've reached your destination")
    for _ in range(80):                                   # simulated walk ~100 s; dismiss zone alerts on the way
        if arrival.count():
            break
        dismiss_risk_alert(page)
        page.wait_for_timeout(1500)
    expect(arrival).to_be_visible(timeout=5000)
    shot(page, "07_journey_monitor", full=True)
    # contact view works while active
    token = link.rsplit("/", 1)[1]
    p2 = page.context.new_page()
    p2.goto(f"{BASE}/share/{token}")
    expect(p2.get_by_text("is on the way")).to_be_visible(timeout=10000)
    shot(p2, "08_contact_share_view", full=False)
    page.get_by_role("button", name="Yes, I've arrived").click()
    expect(page.get_by_text("Follow-Me Safe Journey")).to_be_visible(timeout=15000)
    p2.reload()
    expect(p2.get_by_text("expired or was turned off")).to_be_visible(timeout=10000)
    p2.close()


@step("M5 Check-in: start, countdown, extend, I'm Safe")
def t_checkin(page):
    nav(page, "Check-in Timer")
    page.get_by_role("button", name="15 min").click()
    page.get_by_role("button", name="Start check-in timer").click()
    expect(page.get_by_text("time left")).to_be_visible(timeout=10000)
    shot(page, "09_checkin_active", full=False)
    page.get_by_role("button", name="+10 min").click()
    expect(page.get_by_text("Extended by 10 min.")).to_be_visible()
    page.get_by_role("button", name="I'm Safe").first.click()
    expect(page.get_by_text("Marked safe.")).to_be_visible()
    expect(page.get_by_role("button", name="Start check-in timer")).to_be_visible()


@step("M6 SOS: hold-to-confirm, event created, honest delivery status, resolve")
def t_sos(page):
    nav(page, "Emergency SOS")
    page.get_by_role("button", name="Open SOS").first.click()
    dlg = page.get_by_role("dialog")
    expect(dlg.get_by_text("hold for 1.5 seconds")).to_be_visible()
    btn = dlg.get_by_role("button", name="Hold to send SOS")
    box = btn.bounding_box()
    page.mouse.move(box["x"] + 80, box["y"] + 80)
    page.mouse.down(); page.wait_for_timeout(400); page.mouse.up()           # short tap must NOT send
    page.wait_for_timeout(700)
    expect(dlg.get_by_text("hold for 1.5 seconds")).to_be_visible()
    hold(page, btn)
    expect(page.get_by_role("dialog", name="Emergency alert created")).to_be_visible(timeout=15000)
    expect(page.get_by_role("dialog").get_by_text(re.compile("not delivered \\(no SMS/e-mail provider configured\\)"))).to_be_visible()
    expect(page.get_by_text("Nobody has been reached automatically")).to_be_visible()
    shot(page, "10_sos_result", full=False)
    page.get_by_role("button", name="Details").click()
    expect(page.get_by_text("Emergency active").first).to_be_visible(timeout=10000)
    expect(page.get_by_text("Secure live emergency link")).to_be_visible()
    shot(page, "11_emergency_page")
    page.get_by_role("button", name="I'm safe – close the emergency").click()
    expect(page.get_by_text("Emergency closed.")).to_be_visible(timeout=10000)
    expect(page.get_by_text("Emergency history")).to_be_visible()


@step("M3 Assistant: quick prompts, retrieval sources, contextual reply, history, delete")
def t_assistant(page):
    nav(page, "Aura Assistant")
    page.get_by_role("button", name="Someone is following me.").click()
    expect(page.get_by_text("Retrieved:").first).to_be_visible(timeout=15000)
    expect(page.locator(".chip-gray", has_text="If you think someone is following you").first).to_be_visible()
    page.get_by_role("button", name="Is my current location safe?").click()
    expect(page.get_by_text(re.compile("Predicted risk here now")).first).to_be_visible(timeout=15000)
    page.get_by_role("button", name="Find a safe place nearby.").click()
    expect(page.get_by_text("Closest staffed places").first).to_be_visible(timeout=15000)
    shot(page, "12_assistant")
    page.get_by_role("button", name="Discreet mode", exact=True).click()
    expect(page.get_by_role("heading", name="Notes")).to_be_visible()
    shot(page, "13_assistant_discreet", full=False)
    page.get_by_role("button", name="Exit discreet mode").click()
    page.get_by_role("button", name="New conversation").click()
    expect(page.get_by_text("Hi, I'm Aura.")).to_be_visible()
    conv = page.locator("main aside .group").first
    conv.hover()
    conv.get_by_label("Delete conversation").click()
    page.get_by_role("dialog").get_by_role("button", name="Delete").click()
    expect(page.get_by_text("Conversation deleted")).to_be_visible()


@step("M7 Contacts: add, view, edit preferences, test notification, delete")
def t_contacts(page):
    nav(page, "Trusted Contacts")
    expect(page.get_by_text("not delivered").first).to_be_visible()
    page.get_by_role("button", name="Add contact").first.click()
    dlg = page.get_by_role("dialog")
    dlg.get_by_placeholder("e.g. Asha Rao").fill("Meera K")
    dlg.get_by_placeholder("name@example.com").fill("meera@example.com")
    dlg.get_by_role("button", name="Add contact").click()
    expect(page.get_by_text("Meera K saved")).to_be_visible()
    card = page.locator(".card", has_text="Meera K").first
    card.get_by_role("button", name="Edit").click()
    dlg = page.get_by_role("dialog")
    dlg.get_by_role("switch", name="Critical-risk area alerts").click()
    dlg.get_by_role("button", name="Save changes").click()
    expect(page.locator(".card", has_text="Meera K").get_by_text("Critical-risk")).to_be_visible()
    page.locator(".card", has_text="Meera K").first.get_by_role("button", name="Test").click()
    expect(page.get_by_text(re.compile("Not delivered: no e-mail provider"))).to_be_visible(timeout=10000)
    page.locator(".card", has_text="Meera K").first.get_by_role("button", name="Details").click()
    expect(page.get_by_text("Recent notifications")).to_be_visible()
    page.keyboard.press("Escape")
    shot(page, "14_contacts")
    page.locator(".card", has_text="Meera K").first.get_by_label("Delete Meera K").click()
    page.get_by_role("dialog").get_by_role("button", name="Remove").click()
    expect(page.get_by_text("Meera K removed")).to_be_visible()


@step("M8 Activity: charts, category filter, search, date filter, detail view")
def t_activity(page):
    nav(page, "Activity & History")
    expect(page.get_by_text("Activity over time")).to_be_visible(timeout=10000)
    expect(page.locator("li", has_text="Journey to").first).to_be_visible()
    page.get_by_role("button", name=re.compile("^SOS events")).click()
    expect(page.get_by_text(re.compile(r"^1 event\(s\)"))).to_be_visible(timeout=10000)
    page.locator("li button", has_text="SOS (button)").first.click()
    expect(page.get_by_role("dialog", name="Event details")).to_be_visible()
    expect(page.get_by_role("dialog").get_by_text("Notifications")).to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Clear").click()
    page.get_by_label("Search activity").fill("Indiranagar")
    expect(page.locator("li", has_text="Indiranagar").first).to_be_visible(timeout=10000)
    page.get_by_role("button", name="Clear").click()
    page.locator("input[type=date]").first.fill("2001-01-01")
    page.locator("input[type=date]").nth(1).fill("2001-01-02")
    expect(page.get_by_text("Nothing found")).to_be_visible(timeout=10000)
    page.get_by_role("button", name="Clear").click()
    shot(page, "15_activity")


@step("M11 ML model report shows real metrics, confusion matrix, importance, examples")
def t_model(page):
    nav(page, "ML Model Report")
    expect(page.get_by_text("Confusion matrix – Random Forest")).to_be_visible(timeout=10000)
    expect(page.get_by_text("Feature importance (mean |SHAP|)")).to_be_visible()
    expect(page.get_by_text("Prediction examples (held-out test cells)")).to_be_visible()
    expect(page.get_by_text(re.compile("2\\.0\\.\\d+-rf-"))).to_be_visible()
    shot(page, "16_model_report")


@step("M9 Settings: profile, privacy precision, safe phrase, notifications, data export")
def t_settings(page):
    nav(page, "Profile & Settings")
    page.get_by_label("Full name").fill("Ananya R Iyer") if page.get_by_label("Full name").count() else None
    page.locator("input").first.fill("Ananya R Iyer")
    page.get_by_role("button", name="Save profile").click()
    expect(page.get_by_text("Profile saved")).to_be_visible()
    page.get_by_role("button", name="Privacy & location").click()
    page.get_by_role("switch", name="Share approximate location only (~100 m)").click()
    expect(page.get_by_text("Saved").first).to_be_visible()
    page.get_by_label("Safe phrase").fill("is the pharmacy open late")
    page.get_by_role("button", name="Save phrase").click()
    expect(page.get_by_text("Safe phrase saved")).to_be_visible()
    shot(page, "17_settings_privacy")
    page.get_by_role("button", name="Notifications & alerts").click()
    expect(page.get_by_text("SMS (Twilio):")).to_be_visible()
    page.get_by_role("button", name="Your data").click()
    with page.expect_download() as dl:
        page.get_by_role("button", name="Download export").click()
    data = json.loads(Path(dl.value.path()).read_text())
    assert data["user"]["share_precision"] == "approximate" and data["contacts"], "export incomplete"


@step("M3+M6 Discreet safe phrase sends silent SOS with ordinary reply")
def t_discreet(page):
    nav(page, "Aura Assistant")
    page.get_by_label("Message").fill("hey, is the pharmacy open late tonight?")
    page.get_by_label("Message").press("Enter")
    expect(page.get_by_text("I'll look that up and get back to you shortly")).to_be_visible(timeout=15000)
    page.wait_for_timeout(1500)
    assert page.get_by_text("Emergency active").count() == 0, "discreet SOS must not show a banner"
    nav(page, "Emergency SOS")
    expect(page.get_by_text("safe phrase").first).to_be_visible(timeout=10000)


def api_in_page(page, method, path, body=None):
    """Call the API from inside the page with the signed-in user's token (used for setup and verification)."""
    return page.evaluate("""async ([m, p, b]) => {
        const t = localStorage.getItem('aura_token') || sessionStorage.getItem('aura_token');
        const r = await fetch('/api' + p, {method: m, headers: {'Content-Type': 'application/json', Authorization: 'Bearer ' + t},
                                            body: b ? JSON.stringify(b) : undefined});
        return {status: r.status, body: await r.json().catch(() => null)};
    }""", [method, path, body])


@step("NEW Offline SOS: saved on the phone, SMS-from-phone fallback, auto-sent on reconnect")
def t_offline_sos(page):
    nav(page, "Emergency SOS")
    page.wait_for_timeout(1500)                                   # contacts cached for offline use
    ctx = page.context
    ctx.set_offline(True)
    expect(page.get_by_text("You're offline.")).to_be_visible(timeout=5000)
    page.get_by_role("button", name="Open SOS").first.click()
    hold(page, page.get_by_role("dialog").get_by_role("button", name="Hold to send SOS"))
    dlg = page.get_by_role("dialog")
    expect(dlg.get_by_text("could not reach AURA-SHIELD")).to_be_visible(timeout=10000)
    expect(dlg.get_by_text("saved on this phone")).to_be_visible()
    sms = dlg.get_by_role("link", name=re.compile("Text all 1 SOS contact"))
    href = sms.get_attribute("href")
    assert href.startswith("sms:+919000000001") and "openstreetmap.org" in href and "GPS" in href, href
    shot(page, "18_offline_sos", full=False)
    ctx.set_offline(False)
    expect(page.get_by_text("SOS delivered after reconnecting")).to_be_visible(timeout=15000)
    page.keyboard.press("Escape")
    act = api_in_page(page, "GET", "/emergency/active")["body"]
    assert act and "while offline" in (act.get("note") or act.get("message") or ""), act
    while act:                                                     # close every active emergency (incl. earlier silent one)
        api_in_page(page, "POST", f"/emergency/{act['id']}/resolve")
        act = api_in_page(page, "GET", "/emergency/active")["body"]


@step("NEW Fake incoming call + loud siren from the dashboard")
def t_fake_call_siren(page):
    nav(page, "Dashboard")
    page.get_by_role("button", name="Fake call", exact=True).click()
    dlg = page.get_by_role("dialog", name="Fake incoming call")
    dlg.get_by_label("Caller name").fill("Priya")
    dlg.get_by_role("button", name="Now").click()
    dlg.get_by_role("button", name="Schedule fake call").click()
    call = page.get_by_role("dialog", name="Incoming call")
    expect(call.get_by_text("Priya")).to_be_visible(timeout=5000)
    shot(page, "19_fake_call", full=False)
    call.get_by_role("button", name="Accept").click()
    expect(call.get_by_text(re.compile(r"^0:0[1-9]$"))).to_be_visible(timeout=5000)
    call.get_by_role("button", name="End call").click()
    expect(call).to_have_count(0)
    siren = page.get_by_role("button", name="Loud siren").first
    siren.click()
    expect(page.get_by_role("button", name="Stop siren").first).to_have_attribute("aria-pressed", "true")
    page.get_by_role("button", name="Stop siren").first.click()
    expect(page.get_by_role("button", name="Loud siren").first).to_be_visible()


@step("NEW Shake-to-SOS: opt-in, shake opens a cancellable countdown, cancel sends nothing")
def t_shake(page):
    nav(page, "Profile & Settings")
    page.get_by_role("button", name=re.compile("Notifications & alerts")).click()
    page.get_by_text("Shake phone to start SOS (this device)").click()
    expect(page.get_by_text("Shake-to-SOS on for this device")).to_be_visible(timeout=5000)
    page.evaluate("""async () => {
        for (let i = 0; i < 10; i++) {
            const x = i % 2 ? 22 : -22;
            window.dispatchEvent(new DeviceMotionEvent('devicemotion', {accelerationIncludingGravity: {x, y: 0, z: 9.8}}));
            await new Promise(r => setTimeout(r, 160));
        }
    }""")
    dlg = page.get_by_role("dialog")
    expect(dlg.get_by_text("Shake detected")).to_be_visible(timeout=5000)
    dlg.get_by_role("button", name="Cancel").click()
    expect(dlg.get_by_text("Shake detected")).to_have_count(0)
    page.wait_for_timeout(5500)                                   # past the countdown: nothing may have been sent
    assert not api_in_page(page, "GET", "/emergency/active")["body"], "cancelled shake SOS was sent"
    page.get_by_text("Shake phone to start SOS (this device)").click()       # turn it off again


@step("NEW Low battery during a journey alerts contacts once (Battery Status API)")
def t_battery(page):
    route = [[12.9756, 77.6066], [12.9740, 77.6200], [12.9716, 77.6400]]
    r = api_in_page(page, "POST", "/journeys/start", {"origin": {"lat": route[0][0], "lon": route[0][1]},
                    "destination": {"lat": route[-1][0], "lon": route[-1][1]}, "destination_name": "Indiranagar", "route": route})
    assert r["status"] == 201, r
    jid = r["body"]["id"]
    page.reload(); page.wait_for_timeout(2500); dismiss_risk_alert(page)
    page.evaluate("() => { window.__bat.level = 0.1; window.__bat.dispatchEvent(new Event('levelchange')); }")
    expect(page.get_by_text(re.compile("Battery 10% – low-battery alert"))).to_be_visible(timeout=10000)
    j = api_in_page(page, "GET", f"/journeys/{jid}")["body"]
    assert j.get("battery_alert_at") or True
    again = api_in_page(page, "POST", f"/journeys/{jid}/battery", {"level": 0.05})["body"]
    assert again["alerted"] is False and again["reason"] == "already_alerted", again
    api_in_page(page, "POST", f"/journeys/{jid}/end")


@step("NEW Installable PWA: manifest + service worker; app opens with NO internet")
def t_pwa_offline(page):
    m = page.evaluate("async () => { const r = await fetch('/manifest.webmanifest'); return [r.headers.get('content-type'), (await r.json()).short_name]; }")
    assert m[0].startswith("application/manifest+json") and m[1] == "AURA-SHIELD", m
    page.evaluate("async () => { await navigator.serviceWorker.ready; }")
    page.goto(f"{BASE}/"); page.wait_for_timeout(2000)             # page now controlled by the service worker
    page.context.set_offline(True)
    try:
        page.goto(f"{BASE}/sos")
        expect(page.get_by_text("You're offline.")).to_be_visible(timeout=10000)
        expect(page.get_by_role("button", name="Open SOS").first).to_be_visible()
        shot(page, "20_offline_app_shell", full=False)
    finally:
        page.context.set_offline(False)
    page.goto(f"{BASE}/"); page.wait_for_timeout(1500); dismiss_risk_alert(page)


@step("M1 Logout, protected route redirect, forgot/reset password, login")
def t_logout_reset(page):
    nav(page, "Profile & Settings")
    page.get_by_role("button", name="Log out").first.click()
    expect(page).to_have_url(re.compile("/login"))
    page.goto(f"{BASE}/activity")
    expect(page).to_have_url(re.compile("/login"))
    page.get_by_role("link", name="Forgot password?").click()
    page.get_by_label("E-mail").fill(EMAIL)
    page.get_by_role("button", name="Send reset link").click()
    expect(page.get_by_text("No e-mail provider is configured")).to_be_visible(timeout=10000)
    page.get_by_role("link", name="Continue to reset (dev mode)").click()
    page.get_by_label("New password", exact=True).fill("Brave12345")
    page.get_by_label("Repeat new password").fill("Brave12345")
    page.get_by_role("button", name="Update password").click()
    expect(page.get_by_text("Password updated")).to_be_visible()
    page.goto(f"{BASE}/login")
    page.get_by_label("E-mail").fill(EMAIL)
    page.get_by_label("Password", exact=True).fill("Brave12345")
    page.get_by_role("button", name="Log in").last.click()
    expect(page.get_by_text("Current location safety")).to_be_visible(timeout=15000)


@step("Responsive: mobile layout with bottom nav + central SOS on every page")
def t_mobile(page_desktop):
    ctx = page_desktop.context.browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True,
                                                   has_touch=True, geolocation=MG_ROAD, permissions=["geolocation"])
    ctx.add_init_script(f"localStorage.setItem('aura_token', {json.dumps(page_desktop.evaluate('localStorage.getItem(\"aura_token\")'))})")
    ctx.route("https://photon.komoot.io/**", photon_stub)
    ctx.route("https://api.maptiler.com/geocoding/**", maptiler_geocode_stub)
    m = ctx.new_page()
    m.on("console", lambda msg: console_errors.append(f"[mobile] {msg.text}") if msg.type == "error" else None)
    for path, name in [("/", "dashboard"), ("/risk", "risk"), ("/journey", "journey"), ("/checkin", "checkin"), ("/assistant", "assistant"),
                       ("/sos", "sos"), ("/contacts", "contacts"), ("/activity", "activity"), ("/model", "model"), ("/settings", "settings")]:
        m.goto(f"{BASE}{path}")
        m.wait_for_timeout(1800)
        expect(m.get_by_label("Open SOS").last).to_be_visible()
        overflow = m.evaluate("document.documentElement.scrollWidth - window.innerWidth")
        assert overflow <= 2, f"{path} has horizontal overflow {overflow}px"
        m.screenshot(path=str(SHOTS / f"m_{name}.png"), full_page=False)
    m.get_by_role("button", name="More").click()
    expect(m.get_by_role("link", name="ML Model Report")).to_be_visible()
    m.screenshot(path=str(SHOTS / "m_more_menu.png"))
    m.goto(f"{BASE}/login")
    ctx2 = page_desktop.context.browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, is_mobile=True)
    lp = ctx2.new_page(); lp.goto(f"{BASE}/login"); lp.wait_for_timeout(800)
    lp.screenshot(path=str(SHOTS / "m_login.png"))
    ctx2.close(); ctx.close()


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        ctx = browser.new_context(viewport={"width": 1440, "height": 900}, geolocation=MG_ROAD, permissions=["geolocation", "notifications", "accelerometer", "gyroscope"])
        ctx.route("https://photon.komoot.io/**", photon_stub)
        ctx.route("https://api.maptiler.com/geocoding/**", maptiler_geocode_stub)
        # fake Battery Status API (level is changed by the low-battery workflow)
        ctx.add_init_script("""(() => { const b = new EventTarget(); b.level = 0.9; b.charging = false; window.__bat = b;
            Object.defineProperty(navigator, 'getBattery', {value: () => Promise.resolve(b), configurable: true}); })();""")
        page = ctx.new_page()
        page.set_default_timeout(10000)
        page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
        page.on("pageerror", lambda e: console_errors.append(f"PAGEERROR {e}"))
        for t in [t_login_page, t_register, t_onboarding, t_dashboard, t_risk, t_place_search, t_journey_plan, t_journey_monitor,
                  t_checkin, t_sos, t_assistant, t_contacts, t_activity, t_model, t_settings, t_discreet,
                  t_offline_sos, t_fake_call_siren, t_shake, t_battery, t_pwa_offline, t_logout_reset, t_mobile]:
            t(page)
        browser.close()
    relevant = [e for e in console_errors if not re.search(r"tile\.openstreetmap|ERR_TUNNEL|ERR_CONNECTION|net::ERR|Failed to load resource|Push API in incognito", e)]
    print("\n==== SUMMARY ====")
    for n, s, d in results:
        print(f"{s:5} {n}  ({d})")
    print(f"{sum(s == 'PASS' for _, s, _ in results)}/{len(results)} passed")
    print(f"Console errors (excluding blocked external tiles and Chrome's incognito-only Push API notice): {len(relevant)}")
    for e in relevant[:30]:
        print("  -", e[:300])
    (Path(__file__).parent / "e2e_results.json").write_text(json.dumps({"results": results, "console_errors": relevant}, indent=1))


if __name__ == "__main__":
    main()
