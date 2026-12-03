# AURA-SHIELD

AURA-SHIELD is a safety companion for people who want practical support while travelling or moving through unfamiliar areas. It combines location-aware risk information with journeys, check-ins, trusted contacts, emergency SOS, and an in-app safety assistant.

The application is designed for Bengaluru and Hyderabad. Incident records used by the predictive model are synthetic; nearby facilities such as police stations and hospitals are retrieved from OpenStreetMap data.

## What it provides

- Account creation, onboarding, session management, password reset, and privacy controls.
- A dashboard with current risk, contributing factors, nearby help, alerts, and recent activity.
- Follow-Me journeys with route comparison, live location updates, deviation checks, check-ins, and expiring share links.
- Emergency SOS with trusted contacts, location sharing controls, delivery status, and resolution history.
- Scheduled check-ins that can escalate to trusted contacts when they are missed.
- A retrieval-based safety assistant with optional Anthropic-generated replies.
- Risk analysis, heatmaps, nearby incidents, risk-aware route comparisons, and an ML model report.
- Optional SMS, e-mail, and Web Push notifications.
- Offline-capable safety tools, including an SOS SMS fallback, an audible siren, and a fake incoming call.

## Technology

- Frontend: React, React Router, Vite, Tailwind CSS, Leaflet, Recharts, and Vitest.
- Backend: FastAPI, Pydantic, SQLite, PyJWT, and an asynchronous background worker.
- Data and ML: pandas, NumPy, scikit-learn, XGBoost, SHAP, and joblib.
- External services: OpenStreetMap/Overpass, Photon, OSRM, and optional MapTiler, Stadia, Anthropic, Twilio, SMTP, and Web Push providers.

## Repository layout

```text
backend/
  app/              FastAPI routes, domain services, persistence, and worker code
  data/             Incident data, facility data, and the safety knowledge base
  models/           Trained model outputs and evaluation metrics
  tests/            Backend API, security, feature, and data-retrieval tests
  static/           Built frontend served by FastAPI
frontend/
  src/pages/        Route-level screens
  src/components/   Shared UI, map, safety, and form components
  src/__tests__/    Vitest and React Testing Library tests
ml/                 Resource retrieval, synthetic data generation, and model training
tests_e2e/          Playwright workflows and map/service test helpers
reports/            Model evaluation output and visual reports
run.ps1             Windows setup and start script
run.sh              macOS/Linux setup and start script
```

At runtime, the browser talks to the FastAPI application through `/api`. In production-style mode, FastAPI serves the built React application from `backend/static`. During frontend development, Vite serves the React application and proxies `/api` to the backend.

## Requirements

- Python 3.11 or newer
- Node.js 18 or newer
- Internet access for the initial OpenStreetMap resource retrieval and for live map, geocoding, and routing providers

## Setup and run

### Windows

From the repository root in PowerShell:

```powershell
.\run.ps1 -Setup
.\run.ps1
```

The setup step creates `.venv`, installs backend dependencies, prepares the data, trains the model, installs frontend dependencies, and builds the frontend. Later runs start FastAPI on `http://localhost:8000`.

### macOS or Linux

```bash
./run.sh --setup
./run.sh
```

The application is then available at `http://localhost:8000`. FastAPI's interactive API documentation is at `http://localhost:8000/docs`.

### Frontend development

Run the backend first, then start Vite in a second terminal:

```bash
cd frontend
npm install
npm run dev
```

Use the URL printed by Vite. The Vite server proxies API requests to the backend; check `frontend/vite.config.js` if your backend is running on a non-default port.

## Configuration

Optional configuration is loaded from `backend/.env`. Start with the example file:

```bash
cp backend/.env.example backend/.env
```

On Windows, copy the file through Explorer or PowerShell and then edit it locally. The example file documents map provider keys, public URLs, Anthropic, Twilio, SMTP, Web Push, JWT, CORS, timezone, worker, routing, geocoding, and city-data settings.

The local `.env`, generated JWT secret, VAPID private key, database, caches, models, and build output must not be committed. Do not put production credentials in the repository or in issue reports.

## Tests

Backend tests:

```bash
cd backend
python -m pytest -q tests
```

Frontend tests:

```bash
cd frontend
npm test
```

End-to-end tests require the application to be running and a browser environment with Playwright/Chrome available:

```bash
python tests_e2e/e2e_test.py http://127.0.0.1:8000
python tests_e2e/map_test.py http://127.0.0.1:8000
python tests_e2e/hyderabad_test.py http://127.0.0.1:8000
```

The Hyderabad workflow and the slow city-build test require the corresponding data-building path and may need internet access. External delivery providers are mocked in automated tests; live SMS, e-mail, push delivery, and hosted map services are not fully verified by the local test suite.

## Data and model boundaries

- Incident records are synthetic and should not be treated as official crime statistics or as a guarantee of personal safety.
- Police, hospital, and fire-station locations are retrieved from OpenStreetMap and can become stale or unavailable.
- Risk predictions are limited to supported city coverage and the available trained model. Locations outside coverage are reported as insufficient data.
- Routes are labelled by the application as fastest or lower-risk comparisons; the application does not guarantee that any route is safe.
- SMS and e-mail statuses distinguish provider acceptance from confirmed delivery. Delivery confirmation depends on provider callbacks and public deployment configuration.
- Location access and notification permissions are opt-in browser capabilities. Some offline and background features vary by browser and device.

## Further documentation

- [AUDIT_REPORT.md](./AUDIT_REPORT.md) records historical audit findings and verification notes.
- [TESTING_REPORT.md](./TESTING_REPORT.md) records the historical module and workflow test results.
- [CHANGES.md](./CHANGES.md) records historical implementation changes.
- [reports/model_evaluation.md](./reports/model_evaluation.md) describes the trained model and its evaluation output.

These reports are supporting records; this README is the current setup and architecture guide.
