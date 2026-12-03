# AURA-SHIELD v2 – Module-wise Testing Report

_Date: 28 Nov 2026 · environment: Linux, Python 3.13, Node 22, headless Google Chrome (Playwright)_

> **Latest:** the full system audit (phase 3) is in **AUDIT_REPORT.md** – 95 backend tests, 21 frontend unit tests,
> 18 browser workflows and 17 map/GPS checks, all passing, with every feature classified WORKING / PARTIALLY WORKING /
> FAILED / NOT TESTABLE. The tables below are the earlier v2 report and are kept for history.

## Summary

| Suite | Scope | Result |
|---|---|---|
| Backend API tests – `backend/tests/test_api.py` | 61 tests: every module, authorization, validation, scheduler, privacy, ML report | **61 / 61 passed** |
| End-to-end browser tests – `tests_e2e/e2e_test.py` | 18 workflows through the real UI against the real API (desktop 1440×900 + mobile 390×844) | **18 / 18 passed**, 0 console errors |
| Production build – `npm run build` | Vite + Tailwind | builds with no errors |
| ML pipeline – `python ml/train.py` | preprocessing → features → 3-fold CV → hold-out test → persistence → report | completes in ~130 s (2 CPU cores) |
| Legacy database migration | v1 `aura_shield.db` (demo account) opened by v2 | migrated in place; demo login and all endpoints work |

Screenshots of every page (desktop + mobile) are in `tests_e2e/screenshots/`; raw results in `tests_e2e/e2e_results.json`.

## How external services were handled in testing
| Service | In tests |
|---|---|
| Twilio SMS / SMTP e-mail | **No credentials available.** The real `notify.deliver` path ran with a fake provider injected (success and failure cases), and with no provider (status `no_provider`). Real delivery is **untested**. |
| Anthropic LLM | **No API key.** Tested: the `not_configured` path, an injected LLM response (checks retrieval happens before generation), and an API-error fallback. A live Claude call is **untested**. |
| OSRM routing | Blocked in the sandbox. The straight-line fallback was tested end to end; ranking was tested with injected multi-route OSRM responses. A live OSRM call is **untested** in this environment (the code path is unchanged from v1). |
| Photon place autocomplete | Blocked in the sandbox. Browser tests intercept it with a response in Photon's format, so the UI integration is tested; the live service is **untested**. |
| OpenStreetMap tiles | Blocked in the sandbox. The heatmap, markers and routes render; base tiles appear as blank lavender. |

## Module-by-module results

| Module | Backend tests (what is verified) | Browser workflow | Result |
|---|---|---|---|
| **1 Auth & onboarding** | register / login / profile; password-strength + duplicate validation; 401 on every protected route; forgot → reset (no account enumeration, single-use token); change password revokes other sessions; logout-all; consent + onboarding flags | register (validation blocks a weak password) → onboarding: add contact, allow location, allow notifications → dashboard; logout → protected-route redirect → forgot / reset → login | ✅ |
| **2 Dashboard** | empty state for a new user (no fake values); live risk + 3-slot forecast + nearby help + active journey / check-in + counts | live GPS risk gauge, factors, confidence / coverage, contacts, sharing status, nearby police & hospitals, zone-entry alert pop-up | ✅ |
| **3 AI assistant** | retrieval returns the right knowledge-base document; all 7 spec quick prompts map to the right intent; contextual risk + nearest resources; emergency → SOS with **true delivery status**; Insufficient Data outside coverage; no-location notice; safe phrase → silent SOS with innocuous reply; LLM used when available with retrieved context; LLM failure → fallback; conversation persistence, deletion, per-user isolation; `/assistant/resources` incl. no-match | quick prompts show "Retrieved:" sources and contextual replies; discreet text-only mode; delete conversation; safe phrase sends a silent SOS with **no visible banner** | ✅ |
| **4 Follow-Me journeys** | start with selected contacts only; one active journey; progress / ETA / remaining; arrival detection; GPS fixes with poor accuracy ignored; one off-route fix does not alert; 2 → user asked first; 4 → contacts notified; "I'm OK" snoozes; "I need help" → SOS; link expiry + revoke + new token; journey check-in → contacts → automatic SOS; other users get 404 | plan → compare routes → choose contacts → start (honest "link NOT delivered" toast) → simulated walk with deviation → "Are you OK?" prompt → zone alert → arrival prompt → confirm → contact share page stops working | ✅ |
| **5 Smart check-in** | reminder → overdue → no escalation inside grace → escalation to the **selected contact only**, with latest location + timestamp; all-clear on confirm; extend; cancel; `share_location_in_alerts=off` honoured; validation | start (15 min) → live countdown ring → +10 min → I'm Safe | ✅ |
| **6 Emergency SOS** | without a provider: event created, `contacts_notified = 0`, status `no_provider` (never "success"); with a provider: delivered, secure link in the SMS, public emergency view, live location updates, resolve kills the link; last-known location fallback or explicit "not available"; approximate precision applied; legacy endpoints | short tap does **not** send; 1.5 s hold sends → honest "not delivered" result → emergency page with link + delivery list → resolve → history | ✅ |
| **7 Trusted contacts** | CRUD, phone/e-mail required, per-user authorization (404 for others), test notification reports `no_provider` / `failed` (with error) / `sent` | add, edit preferences, test ("Not delivered: no e-mail provider"), details with notification history, delete | ✅ |
| **8 Activity & history** | all categories aggregated; category / search / date filters; detail view with notifications; daily stats; invalid category → 422 | stacked activity chart, assessment-level pie, delivery-status chart, filter SOS, open detail, search, empty date range | ✅ |
| **9 Profile, privacy & settings** | export contains all personal tables (no share tokens); selective delete; account delete cascades; withdrawing location consent erases the stored location; retention purge removes old assessments; safe-phrase validation | profile save, approximate precision, safe phrase, notification settings, JSON export downloaded and checked | ✅ |
| **10 Location intelligence** | current-location assessment stored; deterministic (not random); score 0–100, probabilities sum to 1; time-of-day + weekday/weekend variants; Insufficient Data outside coverage; heatmap counts; nearby incidents within radius; alert preferences; zone entry alert + duplicate suppression (stay, re-entry inside cool-down); consent required; route ranking flags high-risk segments, never uses "Safest"; routing fallback | assess my GPS location, switch Night / Weekend, click the map, area insights, alert preferences, place search → assessment | ✅ |
| **11 ML model report** | report version = loaded model version; metrics in [0,1]; confusion-matrix total = test-set size; importance, CV, examples present; **"not_trained"** when metrics are absent | metrics tiles, model comparison, confusion matrix, SHAP importance, prediction examples, version | ✅ |

## End-to-end workflows required by the spec
| Workflow | Covered by |
|---|---|
| Registration → Login → Dashboard | E2E M1 + M2 |
| Dashboard → Journey → Location Tracking → Completion | E2E M4 ×2, `TestJourney.test_lifecycle_progress_arrival_completion` |
| Journey → Check-in → Confirmation | `test_journey_checkin_escalation_to_auto_sos`, E2E journey "I'm safe" + M5 |
| SOS → Location Retrieval → Contact Notification | E2E M6, `TestEmergency` (device location, last-known fallback, delivery statuses) |
| AI Assistant → Retrieval → Contextual Response | E2E M3, `test_retrieval_contextual_reply_and_history`, `test_llm_used_when_available` |
| Location → Risk Assessment → Heatmap | E2E M10, `TestRisk` |
| Route Planning → Risk Comparison → Safer Route | E2E M4+M10, `test_safer_routes_ranking` |
| ML Training → Evaluation → Model Report | `ml/train.py` run + `test_model_report_uses_real_evaluation` + E2E M11 |

## ML evaluation (actual output of `ml/train.py`)
21,272 cell × slot rows (15,952 train / 5,320 test, spatial hold-out), 17 features, 12,416 incidents.

| Model | Accuracy | Precision (macro) | Recall (macro) | Macro F1 | ROC-AUC | 3-fold CV macro F1 |
|---|---|---|---|---|---|---|
| Baseline (history only) | 0.770 | 0.652 | 0.619 | 0.633 | – | – |
| **Random Forest (deployed)** | **0.812** | **0.701** | **0.686** | **0.692** | **0.929** | 0.670 ± 0.011 |
| Gradient Boosting | 0.736 | 0.639 | 0.713 | 0.665 | 0.907 | 0.651 ± 0.008 |
| XGBoost | 0.750 | 0.663 | 0.709 | 0.677 | 0.915 | 0.666 ± 0.010 |

v1's macro-F1 (0.757) is not directly comparable: v2 predicts 8 slots instead of 4 (weekday/weekend split), and the weekend labels are sparser and noisier. Because the incidents are **synthetic**, these numbers show that the pipeline works, not real-world accuracy.

## Bugs found and fixed during testing
1. **Share-link expiry used the wall clock instead of the scheduler's time** (`worker.expiry_tick`), so expiry did not follow the scheduler. Fixed.
2. **Page transitions mounted each page twice** (`AnimatePresence mode="wait"` rendered the new route inside the exiting container). Input typed during the transition was lost and API calls were doubled. Switched to enter-only transitions.
3. **React crash on the Assistant page in current Chrome**: `scrollIntoView()` now returns a Promise, which React treated as an effect cleanup. Fixed (block-bodied effects).
4. **Logo and risk gauge disappeared on mobile**: duplicate SVG gradient IDs resolved to a copy inside the hidden desktop sidebar. Unique per-instance IDs now.
5. **Assistant overflowed horizontally on phones** (grid min-width). Fixed.
6. **Discreet safe-phrase SOS was visible**: it created an on-screen alert and banner. It is now stored as already-seen and hidden from banners.
7. **Deviation counter could skip its escalation threshold after an "I'm OK" snooze.** The counter now resets during the snooze.
8. **v1 issues fixed during the audit**: `shap` was missing from `requirements.txt`; time-of-day used the server clock instead of Bengaluru time; outside Bengaluru the app silently substituted MG Road as the user's GPS position (fabricated location); notifications were marked "simulated" yet SOS reported "N contacts alerted"; `PUT /contacts` accepted a contact with no phone or e-mail.

## Responsive design
On a 390×844 mobile viewport all 10 app pages render with no horizontal overflow (checked automatically). The bottom navigation with the central SOS button and the "More" drawer are present on every page. The desktop layout has a fixed sidebar, a floating SOS button and a sticky top bar.

## Design pass 2 – regression check
After the illustration and banner redesign, the full suites were rerun: **61/61 API tests** and **18/18 browser workflows** passed with 0 console errors. Desktop (1440 px), tablet (820 px) and phone (390 px) screenshots were reviewed for every module. One issue found and fixed: on phones the Assistant scrolled the whole page instead of just the chat panel.

## Pass 3 – final login & polish
Rerun after the login rebuild and the app-wide art changes: **61/61 API tests** and **18/18 browser workflows** passed with 0 console errors. Extra checks:
- butterfly animations run normally, and with the OS "reduce motion" setting every animation is `none`
- with "Remember me" unchecked, the session is stored only in `sessionStorage`
- login reviewed at 1440, 1024 and 390 px widths; the illustration is never cropped

## Pass 4 – map rendering & live GPS
**Root cause** of the 403 tiles: the `Referrer-Policy: no-referrer` header that v2 added. Browsers then sent tile requests without a Referer, which OpenStreetMap's tile servers reject.

`tests_e2e/map_test.py` – **16 / 16 passed** (real Chrome, emulated device GPS):
tiles render after loading, and every tile request carries an origin-only `Referer: http://127.0.0.1:8000/` with no path · zoom and pan load new tiles · the marker shows the real device position with accuracy and fix time · the marker moves when the device moves · GPS and searched coordinates reach the risk API and are stored · heatmap, hotspot and resource overlays draw · no console errors · provider HTTP 403 is explained and tile requests stop · missing API key names `MAPTILER_API_KEY` · offline / back-online states · no permission shows "Location permission required" with no fake location · ±450 m fix shows "GPS signal inaccurate" · live journey: 3–4 device fixes stored, progress calculated, and **no pings after the journey is cancelled** · mobile map size.

**Not verifiable in this sandbox:** all external tile, geocoding and routing hosts are blocked here, so tile requests were intercepted and answered with locally drawn tiles (or a 403) to exercise every path. Real CARTO / MapTiler / OSM tiles, live Photon search and OSRM routing must be confirmed on your machine. Run `python tests_e2e/map_test.py --live` there to use real tiles.

Totals after pass 4: **64/64 API tests**, **18/18 app workflows**, **16/16 map checks**.

## Known limitations
* Live updates use polling (alerts every 12 s, safety status every 15 s, dashboard every 20 s), not Firebase/WebSockets. Browser notifications fire only while the app is open in a tab (no FCM/service-worker push).
* SQLite is fine for a single server; use Postgres for multi-instance deployments.
* User incident reports are stored as *unverified* and are not fed to the model automatically. That is deliberate: they need verification first.
