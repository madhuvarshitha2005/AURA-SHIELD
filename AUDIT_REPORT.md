# AURA-SHIELD – System Audit Report

_Date: 28 Nov 2026 · Environment: Linux sandbox, Python 3.13, FastAPI 0.165, Node 22, headless Google Chrome (Playwright)._
_The sandbox blocks outbound traffic to third-party APIs (MapTiler, Twilio, SMTP, Anthropic, OSRM, push services). Anything
that depends on a live third-party call is marked **NOT TESTABLE**. It is never marked working._

## 1. Results at a glance

| Suite | What it covers | Result |
|---|---|---|
| Backend API – `backend/tests/test_api.py` | 64 tests across all 11 modules and the spec workflows | **64 / 64 passed** |
| Backend audit – `backend/tests/test_audit.py` (new) | 31 tests: cross-user isolation, expired or forged JWT, rate limit, time zones, stale GPS, duplicate SOS, exactly-once escalation (incl. 3 concurrent workers), retries, Twilio receipts, Web Push, worker isolation, map config | **31 / 31 passed** |
| Frontend unit – `frontend/src/__tests__` (new, Vitest + React Testing Library) | auth storage / Remember me, API client errors, server-clock sync, MapTiler geocoding, delivery labels, Insufficient Data badge, countdown, contact form validation | **21 / 21 passed** |
| Browser workflows – `tests_e2e/e2e_test.py` | 18 end-to-end workflows through the real UI and API (desktop + mobile) | **18 / 18 passed**, 0 console errors* |
| Map & GPS – `tests_e2e/map_test.py` | 17 checks: tiles, Referer, MapTiler URLs, zoom/pan, GPS marker, watchPosition, search, overlays, 403 / missing-key / offline / denied / inaccurate states, journey tracking, mobile | **17 / 17 passed** (tiles intercepted – see §4) |
| Production build – `npm run build` | Vite + Tailwind | builds with no errors |

\* One message is excluded from the count. Chrome prints *"Push API not supported in incognito"* because Playwright contexts are incognito. It comes from the test browser and is not an application error.

**Totals: 95 backend + 21 frontend unit + 35 browser checks = 151 automated checks, all passing.**

No real SMS, e-mail or push message was sent during testing. Every provider was mocked, as the spec requires.

---

## 2. Feature classification

Legend: **WORKING** = verified by automated tests, including the error paths. **PARTIALLY WORKING** = works with a stated limitation. **FAILED** = known broken. **NOT TESTABLE** = needs a live third-party service or a physical device that this environment cannot reach.

### Module 1 – Authentication & onboarding
| Feature | Status | Evidence |
|---|---|---|
| Register / login / profile / validation | WORKING | API tests + E2E M1 |
| Remember me (localStorage vs sessionStorage) | WORKING | Vitest `api.test.js` |
| Logout, logout-all (token versioning), password change revokes sessions | WORKING | API tests |
| Expired, forged and malformed JWT rejected (401) | WORKING | `test_audit.py` |
| Login brute-force limit (8 failures / 15 min → 429) | WORKING | **New**, `test_login_rate_limit` |
| Forgot / reset password, single-use token, no account enumeration | WORKING | API + E2E |
| Password-reset e-mail actually delivered | NOT TESTABLE | needs SMTP credentials |
| Onboarding: contact, location and notification permissions | WORKING | E2E M1 |

### Module 2 – Dashboard
| Live risk, factors, forecast, contacts, nearby help, journey / check-in status | WORKING | E2E M2 |

### Module 3 – AI assistant
| Feature | Status | Evidence |
|---|---|---|
| Intent model + retrieval over the safety knowledge base, history, delete | WORKING | API + E2E M3 |
| Discreet mode / safe phrase → silent SOS | WORKING | E2E M3+M6 |
| LLM-written replies (Anthropic) | NOT TESTABLE | no API key; the fallback and the injected-response paths are tested |

### Module 4 – Follow-Me journey
| Feature | Status | Evidence |
|---|---|---|
| Route planning with risk comparison (OSRM) | PARTIALLY WORKING | ranking tested with injected OSRM responses; straight-line fallback tested; **live OSRM NOT TESTABLE** |
| Live GPS pings → persistence → progress / ETA | WORKING | E2E M4 + map test (browser geolocation API with emulated coordinates) |
| Stale fixes (> 120 s) stored but never acted on; future timestamps rejected | WORKING | **New**, `test_stale_and_future_gps_fixes` |
| Simulated positions labelled `simulated`; contacts see a "TEST / simulated" warning | WORKING | **New**, source field + Share page label |
| Deviation detection (GPS-noise aware) + escalation | WORKING | API tests |
| Arrival detection and confirmation | WORKING | E2E M4 |
| Arrival check-in from the journey (ETA + 10 min, server-scheduled) | WORKING (build + API path) | **New** button; uses the tested `/checkins/start` |
| Same map component as the Risk page (MapTiler) | WORKING | `BaseMap` is shared; map test journey check |
| Tracking while the app is **closed** | PARTIALLY WORKING | Browsers stop GPS when the page is closed (a web-platform limit). Check-in deadlines and escalation still fire server-side, so contacts are alerted if you stop responding. |

### Module 5 – Smart check-in (timely alerts – high priority)
| Feature | Status | Evidence |
|---|---|---|
| Reminder → overdue → grace → escalation, scheduled in the backend DB | WORKING | API tests, simulated clock |
| Exactly-once escalation (restart / overlapping workers) | WORKING | **New**: same tick run twice, and 3 concurrent worker threads → 1 SMS |
| Time-zone safety: `expected_at` without offset → 422 | WORKING | **New** |
| Countdown uses the server clock (a wrong phone clock can't shift it) | WORKING | **New**, Vitest skew test |
| Survives server restart | WORKING (by design) | state lives in SQLite; the next tick after a restart processes overdue items. Nothing fires *while* the server is down. |
| Alert latency | ≤ one worker tick (default 10 s, `AURA_WORKER_INTERVAL_S`) after the deadline | |

### Module 6 – Emergency SOS
| Feature | Status | Evidence |
|---|---|---|
| Hold-to-confirm, event record, secure expiring live link, resolve | WORKING | API + E2E M6 |
| Double-tap / retry protection (60 s) – contacts notified once | WORKING | **New**, `test_double_tap_sos_notifies_once` |
| Late GPS fix attached to the active SOS | WORKING | **New** |
| SOS carries location source (GPS / manual) + fix time; stale fixes not sent as "current" | WORKING | **New** |
| No location available → says so (no invented coordinates) | WORKING | API test |

### Module 7 – Trusted contacts & notifications
| Feature | Status | Evidence |
|---|---|---|
| CRUD, per-alert preferences, duplicate-number check | WORKING | API + E2E M7 |
| Honest status model: `accepted`/`sent` (handed to provider) ≠ `delivered` (confirmed) | WORKING | **New**; Vitest checks the UI never shows "Delivered" for unconfirmed messages |
| Failed critical alerts retried (30 s, 2 min, max 3) with claim-before-send | WORKING | **New**: retry → accepted; stops at max attempts |
| Twilio delivery receipts (HMAC-SHA1 signature, out-of-order handling) | WORKING (mocked callbacks) | **New**; forged signature → 403 |
| Real SMS delivery via Twilio | NOT TESTABLE | no credentials |
| Real e-mail delivery via SMTP | NOT TESTABLE | no credentials |
| No provider → "not delivered (no SMS/e-mail provider configured)" | WORKING | API + E2E |

### Push notifications (alerts while the app is closed)
| Feature | Status | Evidence |
|---|---|---|
| Service worker, VAPID keys, subscribe / unsubscribe, outbox, worker delivery | WORKING (server, mocked push service) | **New**, `TestWebPush` |
| Dead subscriptions (404 / 410) removed; "no subscription" recorded honestly | WORKING | **New** |
| Delivery to a real phone / desktop | NOT TESTABLE | headless incognito Chrome has no Push API; needs a real browser. iOS requires the app to be added to the Home Screen. |

### Module 8 – Activity & history
| Filters, search, details, charts | WORKING | E2E M8 |
| Dates in the user's time zone (00:30 IST event lands on the right day) | WORKING | **New**, `test_activity_date_filter_uses_user_timezone` |

### Module 9 – Profile, privacy & settings
| Settings, precision, export, selective delete, account delete | WORKING | API + E2E M9 |

### Module 10 – Predictive location intelligence
| Feature | Status | Evidence |
|---|---|---|
| Current-location + manual assessment, heatmap per slot, hotspots, zone-entry alerts (deduplicated) | WORKING | API + E2E M10 + map test |
| Zone alerts only from real GPS (not manual / simulated) | WORKING | **New** frontend guard |
| Risk predictions reflect **real** crime | PARTIALLY WORKING | the ML pipeline is real (spatial CV, SHAP), but the incident data is **synthetic** and labelled so on every screen. Police / hospital locations are real OSM data. |

### Module 11 – ML model report
| Real metrics, confusion matrix, SHAP importance, version, "not trained" state | WORKING | E2E M11 |

### Maps (MapTiler)
| Feature | Status | Evidence |
|---|---|---|
| `MAPTILER_API_KEY` read from the git-ignored `backend/.env` (not hardcoded, not in the frontend bundle) | WORKING | `/api/config/map` → `maptiler ok`; `grep` of `frontend/` and `backend/app/` finds no key |
| Tile URL `api.maptiler.com/maps/streets-v2/256/{z}/{x}/{y}.png?key=…` with an origin-only Referer | WORKING | map test (requests captured) |
| Place search through MapTiler Geocoding (proximity-biased) | WORKING (request formation + parsing) | map test + Vitest |
| HTTP 403 / missing key / offline / no permission / inaccurate GPS states | WORKING | map test |
| Real MapTiler tiles visible on screen | **NOT TESTABLE here** | the sandbox cannot reach api.maptiler.com (curl → connection refused). Please verify locally (§4). |

---

## 3. Bugs found and fixed in this audit

| # | Severity | Bug | Fix | Test |
|---|---|---|---|---|
| 1 | High | SMS were shown as "delivered" as soon as Twilio **accepted** them | status model accepted/sent/delivered/undelivered/failed; "delivered" only from a signed receipt | `test_twilio_status_callback…`, Vitest DeliveryStatus |
| 2 | High | Twilio status-callback endpoint **crashed** (python-multipart not installed) | form body parsed with the standard library | `test_twilio_status_callback…` |
| 3 | High | Failed SOS / check-in alerts were never retried | retry job with back-off and claim-before-send | `test_failed_sms_is_retried…` |
| 4 | High | Overlapping or restarted workers could send an escalation twice | compare-and-set transitions + per-row savepoints | `test_concurrent_workers…` |
| 5 | High | One failing scheduler job aborted the whole tick (other alerts delayed) | per-job transaction + isolation, status in `/api/health` | `test_one_failing_job…` |
| 6 | High | Double-tapping SOS created two emergencies and notified contacts twice | 60 s duplicate window returns the active event | `test_double_tap_sos…` |
| 7 | High | No alerts when the app was closed | Web Push (service worker, VAPID, outbox) | `TestWebPush` |
| 8 | Medium | Cached / stale GPS fixes could trigger deviation or arrival; future timestamps accepted | stale fixes stored but ignored; future → 422 | `test_stale_and_future…` |
| 9 | Medium | Simulated journey positions looked like real GPS to contacts | `source` on every ping; "TEST / simulated" labels | API + Share page |
| 10 | Medium | Check-in `expected_at` without a time zone was silently read as UTC | rejected with 422 | `test_naive_expected_at…` |
| 11 | Medium | Activity date filter used UTC days (an after-midnight IST event fell on the previous day) | `tz` parameter, local-date filtering | `test_activity_date_filter…` |
| 12 | Medium | `/api/config/status` leaked the MapTiler key (via `geocoder_url`) | key-bearing fields removed | `test_status_endpoint_never_leaks_key` |
| 13 | Medium | No login brute-force protection | 8 failures / 15 min → 429 | `test_login_rate_limit` |
| 14 | Medium | Countdowns used the phone clock | server-clock offset from the `Date` header | Vitest |
| 15 | Medium | SOS with no fix lost the location sent on a second press | the fix is attached to the active event | `test_duplicate_sos_attaches_late_gps_fix` |
| 16 | Low | Retry back-off was computed from the wall clock, not the scheduler's clock | uses the tick's `now` | retry tests |
| 17 | Low | Twilio receipts matched the *oldest* row with a SID; ignored callbacks were reported as "ok" | newest row; result applied / stale / unknown | Twilio test |
| 18 | Low | Unhandled promise rejections (risk prefs, contact lists, location enable, onboarding) | caught, with user-visible messages | build + E2E (0 console errors) |
| 19 | Low | Contact "test message" toast said *delivered* for accepted messages | wording fixed | E2E M7 |
| 20 | Low | `web_push.configured` was always `true` | reports real availability | – |
| 21 | Low | pandas deprecation (`dt.weekday`) | `dt.day_of_week` | warning gone |
| – | (map phase) | OSM tiles HTTP 403 (my earlier `Referrer-Policy: no-referrer`) | `strict-origin-when-cross-origin`; MapTiler configured | map test |

Known failing features: **none found**. Items not verified are listed as NOT TESTABLE above.

---

## 4. MapTiler – what was done and how to verify on your machine

1. The key is stored only in `backend/.env`, which `.gitignore` now excludes along with `.env`, `*.env.local`, the JWT secret, the VAPID private key, DB WAL files and build output. `.env.example` documents the variable without a value.
2. With `AURA_MAP_PROVIDER=maptiler`, the backend serves the tile URL and the geocoder URL from `/api/config/map`. The Risk map, Journey map, Share page and location pickers all use the same `BaseMap` component.
3. In the sandbox, tile requests were captured and answered with stand-in images. This proves the URL, the key parameter, the Referer, zoom/pan and the overlays, but it does not show real MapTiler imagery.

**Verify locally (about 1 minute):**
```bash
curl -o t.png "https://api.maptiler.com/maps/streets-v2/256/0/0/0.png?key=$(grep MAPTILER_API_KEY backend/.env | cut -d= -f2)"   # should save a PNG of the world
./run.sh            # or .\run.ps1 – open http://localhost:8000/risk
python tests_e2e/map_test.py http://127.0.0.1:8000 --live      # map checks against the real provider
```
**Security note:** a MapTiler key is a *browser* key. It appears in tile URLs by design, so it cannot be fully secret. In MapTiler Cloud → Account → Keys, restrict it to your origins (e.g. `http://localhost:8000` and your production domain). Because the key was pasted into this chat, consider rotating it before going to production.

---

## 5. Credentials still required (all optional – the app runs without them)
| Service | Variables | Unlocks |
|---|---|---|
| MapTiler | `MAPTILER_API_KEY` ✅ configured | tiles + geocoding |
| Twilio | `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM` (+ a public https `AURA_PUBLIC_URL` for delivery receipts) | real SMS + confirmed delivery |
| SMTP | `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | e-mail alerts, password-reset e-mails |
| Anthropic | `ANTHROPIC_API_KEY` | LLM-written assistant replies |
| Web Push | none – keys are generated locally (`backend/.vapid_private.pem`, git-ignored) | background notifications |

When testing with real providers, use your own number or e-mail as the only trusted contact.

## 6. Remaining limitations
* **Background GPS:** a web app cannot track location after it is closed. Server-side check-ins cover this, and a native wrapper (Capacitor) would be needed for true background tracking.
* **Scheduler** runs inside the API process. Use a process manager (systemd, Docker restart policy) in production so it restarts automatically. Missed deadlines are processed on the first tick after a restart.
* **Incident data is synthetic**, so risk levels demonstrate the method, not real-world crime. Replace `backend/data` incidents with an authoritative source before relying on predictions.
* **Push on iOS** works only for Home-Screen-installed web apps (iOS 16.4+).
* Single-process SQLite is suitable for a pilot. Multiple API instances would need Postgres plus a single scheduler.

---

## 7. Phase 4 – full re-check, fixes and new features (28 Nov 2026, afternoon)

### Results
| Suite | Result |
|---|---|
| Backend (`test_api.py` 64 + `test_audit.py` 31 + `test_features.py` 14 new) | **109 / 109 passed** |
| Frontend unit (Vitest + RTL) | **30 / 30 passed** (9 new) |
| Browser workflows | **23 / 23 passed** (5 new), 0 console errors |
| Map & GPS | **17 / 17 passed** |

### Retrieval (assistant) – measured and improved
Queries are run through the classifier + retrieval and checked against the correct guidance document.

| Query set | Before | After |
|---|---|---|
| 32 realistic queries (also used while tuning – optimistic) | top-1 21/32 (66 %) · top-3 29/32 | top-1 31/32 (97 %) · top-3 32/32 |
| **20 fresh held-out queries** (written after tuning was frozen – the honest number) | – | **top-1 12/20 (60 %) · top-3 16/20 (80 %)** |

What changed:
* hybrid retrieval (word + character n-grams), which handles typos and word forms
* query normalisation for Hinglish and colloquial phrases ("peecha", "bachao", "uber", "insta"…)
* example questions added to every knowledge-base document
* intent terms only nudge the ranking (weight 0.3, and only when the classifier is fairly sure)
* new **domestic-violence** (181) and **cyber-crime** (1930) intents
* a **"Did you mean…?"** reply with topic chips when both understanding and retrieval are weak, instead of guessing

Limitation: this is still lexical search. A semantic embedding model would lift the held-out score, but installing one was not permitted in this environment. Setting `ANTHROPIC_API_KEY` gives LLM-written answers grounded in the same retrieved documents.

### Location tracking – bugs found and fixed
| Bug | Fix |
|---|---|
| Mobile browsers silently stop `watchPosition` when the screen locks or the tab is backgrounded, and often never resume it | watchdog restarts the watch on return to the foreground, on reconnect, or after 45 s with no fix |
| While standing still, no new fixes arrive, so contacts saw a frozen "last update" | 30 s heartbeat re-sends the current fix (or requests a fresh one) during journeys |
| Pings sent with no network were silently dropped (holes in the track) | offline queue keeps the original fix time and replays it on reconnect |
| GPS pauses when the screen sleeps | Screen Wake Lock during journeys / emergencies, shown in the journey panel |
| Opening the app offline showed the login page, so SOS was unreachable | signed-in session restored from the device when there is no connection; a 401 still signs out |
| A deliberate SOS press within 60 s of a *silent* SOS was merged into it (contacts not alerted again) | duplicate protection now only merges presses of the same kind |
| Modals inside cards were clipped (`backdrop-filter` traps fixed overlays) | all modals rendered through a portal |

### New features
| Feature | Status | Evidence |
|---|---|---|
| **Offline SOS** – saved on the phone and sent automatically on reconnect (the note says when it was pressed; the original fix time is kept); one-tap **SMS from your own phone** to SOS contacts with your location | WORKING | E2E offline workflow, unit tests |
| **Works with no internet** – installable PWA; the service worker caches the app shell so SOS, siren, fake call and 112 open offline | WORKING | E2E (page reloaded while offline) |
| **Fake incoming call** (caller name, delay; ringtone + vibration) | WORKING | E2E + unit test |
| **Loud siren** with screen flash | WORKING | E2E (audible output itself not checked) |
| **Shake-to-SOS** (opt-in per device; 4 firm shakes → 5 s cancellable countdown) | WORKING (emulated motion) | E2E with synthetic motion events + unit tests (walking doesn't trigger, cooldown); real handset NOT TESTABLE here |
| **Low-battery safeguard** – at ≤ 15 % during a journey, contacts get the live link + last position once | WORKING | backend tests + E2E with a mocked Battery API; Battery API exists in Chrome / Edge / Android only (not Safari / iOS) |
| **Arrival check-in** from a journey (ETA + 10 min) | WORKING | (phase 3) |

---

## 8. Phase 5 – Hyderabad location, area names and map search (2 Dec 2026)

### What was wrong (from the user's screenshots, Kukatpally, Hyderabad)
| Problem | Cause | Fix |
|---|---|---|
| "Insufficient Data – outside the area covered by the dataset (Bengaluru)" | the risk model only covered Bengaluru | Hyderabad added as a second city (GHMC + Cyberabad/Rachakonda box); its data is prepared automatically once, in the background |
| From-field search showed *"Location – Tucker, United States"*, *"GPS – Massachusetts"* … | the label "My location (GPS)" was sent as the search text, and search had no country filter | labels are never searched; search limited to India (`country=in`), ranked around your position, with distances |
| No area names anywhere | no reverse geocoding | `/api/geo/reverse` (MapTiler → Photon, cached); names shown on dashboard, top bar, journey, risk map, marker popup, contact share page and in SOS / journey SMS |
| Map could open on Bengaluru if GPS arrived late | map centre fixed at mount | map flies to the first GPS fix; new "My location" button |
| Hyderabad data generator crashed | variable shadowing in `generate_data.py` | fixed; tested end-to-end |
| Area lookup inside an SOS could hit "database is locked" | second DB connection inside the SOS transaction | the caller's connection is reused; a failed lookup never blocks an alert |

Your GPS tracking itself was already correct: the marker was at Kukatpally. The **±82 m** accuracy is what a laptop gets
from Wi-Fi positioning. A phone's GPS is typically 5–15 m outdoors, and the app now says so next to the accuracy.

### Tests (all passing)
| Suite | Result |
|---|---|
| Backend | **125 / 125** + slow Hyderabad build test **1 / 1** (`AURA_SLOW_TESTS=1`: OpenStreetMap download → dataset → training → prediction, in an isolated copy against a mock Overpass) |
| Frontend unit | **31 / 31** (incl. "no US results", distance ranking) |
| Browser workflows | **23 / 23**, 0 console errors |
| Map & GPS | **17 / 17** |
| **Hyderabad user (new)** | **6 / 6**: area named, Hyderabad prediction after the "preparing" state, "My location" never searched, India-only search near you, map tiles cover Kukatpally, tapped points named |

### Honest limits
* **Hyderabad risk levels are trained on SYNTHETIC incident data**, the same documented method the project already used
  for Bengaluru. Only the police, hospital and fire-station locations are real (OpenStreetMap). Every screen says so;
  the levels show how the method works and are **not real crime statistics**. To use real data, replace
  `backend/data/cities/hyderabad/incidents.csv` with real records in the same columns and run `python ml/train.py --city hyderabad`.
* **First start needs internet**, to download Hyderabad's OpenStreetMap data and train (took about 5½ min on the test
  machine, once). Until then the app says "Preparing Hyderabad risk data" and makes no prediction.
* **Not testable in this sandbox:** live MapTiler and Photon area names (mocked here; the parser follows MapTiler's
  documented response format), real tiles, and real Overpass data.
