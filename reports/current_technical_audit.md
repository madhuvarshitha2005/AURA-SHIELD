# AURA-SHIELD — Current Technical Audit

**Audit date:** 2026-12-07  
**Scope:** Source-code, configuration, runtime-status, test, model-report, and evaluation-output audit.  
**Change policy:** Application code was not modified for this audit.

## Executive summary

AURA-SHIELD is an authenticated React single-page application backed by a Python **FastAPI** REST service. It combines a deterministic safety workflow, SQLite persistence, geospatial data and route services, a trained location-risk classifier, a retrieval-based safety assistant, optional Hugging Face adapters, optional LangGraph orchestration, and optional server-side LLM generation.

Two requested technologies are not present as described:

- **Flask:** not used. The implementation uses FastAPI, Uvicorn, Pydantic, and APIRouter modules.
- **TypeScript:** not used in the frontend. The UI is React JavaScript/JSX; `frontend/package.json` has no TypeScript dependency or compiler configuration.

The live backend health endpoint is operational. The current provider status is **not live for NVIDIA generation**: the server detects the NVIDIA key as configured, but the NVIDIA model identifier is still a placeholder, so the provider adapter correctly reports `configured: false`. Anthropic is also not configured. No external generation success or latency is claimed.

## Implementation status matrix

| Capability | Status | Evidence / boundary |
|---|---|---|
| React UI, routing, Tailwind, Vite | Fully implemented | `frontend/src`, `tailwind.config.js`, Vite build and 31 frontend tests pass |
| Python REST backend | Fully implemented | FastAPI application in `backend/app/main.py` |
| SQLite persistence | Fully implemented | `backend/app/db.py`; users, contacts, journeys, pings, alerts, notifications, check-ins, emergencies, assistant data, risk data, audit and push tables |
| Predictive risk model | Fully implemented for the prepared city datasets | Persisted joblib model, precomputed cell/time predictions, spatial hold-out evaluation, SHAP explanations |
| RAG with TF-IDF | Fully implemented and default fallback | Curated safety KB, cleaning, chunking, retrieval, thresholds, citations, evaluation |
| Sentence Transformers + NumPy search | Implemented and tested in the environment | Semantic embeddings worked; NumPy exact cosine search was used because FAISS was unavailable |
| FAISS | Optional, not available in the audited Python 3.15 environment | Code attempts FAISS, then falls back to NumPy |
| Hugging Face NLP | Adapter implemented; opt-in model execution | Disabled by default; deterministic classifier remains available |
| LangGraph | Optional graph implemented with deterministic fallback | LangGraph runtime available in the tested environment; `AURA_USE_LANGGRAPH=0` selects fallback |
| NVIDIA NIM | Provider adapter implemented, not live | Requires valid `NVIDIA_API_KEY` and exact non-placeholder `NVIDIA_MODEL` |
| Anthropic | Preserved optional adapter | Missing key path and injected/mock paths tested; no live call audited |
| SOS and emergency operations | Fully implemented as deterministic backend functionality | Explicit API/UI actions, consented contacts, location sharing, delivery status and resolution |
| Firebase / MongoDB | Not implemented in current source | No active imports, clients, schemas, or routes found |
| Held-out NLP evaluation | Pending | Current NLP score is in-sample development evaluation |
| Live third-party delivery and map/routing verification | Partially verified | Local mocks/fallbacks tested; live providers require credentials/network |

## 1. System architecture

```text
React JSX + Tailwind + Leaflet + Recharts
        │ fetch('/api/...'), bearer JWT
        ▼
FastAPI / Uvicorn REST service
        ├── authentication and authorization
        ├── assistant: classify → retrieve → workflow → compose/provider
        ├── risk API → MultiEngine → trained model and SHAP
        ├── journeys/check-ins/emergency/SOS
        ├── geocoding, routing and resource retrieval
        ├── notification outbox and background worker
        └── SQLite database

External or optional integrations:
  OpenStreetMap/Overpass, Photon, OSRM, optional MapTiler/Stadia,
  optional Twilio/SMTP/Web Push, optional NVIDIA NIM or Anthropic,
  optional Sentence Transformers, FAISS, Transformers and LangGraph.
```

The browser uses React Router for pages and a shared API helper for JSON requests. FastAPI registers domain routers for account, activity, check-ins, geography, risk, safety, push notifications, and the assistant. In production-style mode, FastAPI can serve the built frontend from `backend/static`; Vite proxies `/api` during development.

### Persistence

SQLite is opened with a shared-thread connection and a 15-second timeout. The schema includes `users`, `contacts`, `journeys`, `pings`, `alerts`, `notifications`, `audit_log`, `checkins`, `emergency_events`, `assistant_conversations`, `assistant_messages`, `risk_assessments`, `incident_reports`, `risk_alerts`, `password_resets`, `push_subscriptions`, `geocode_cache`, and `push_outbox`. There is no MongoDB repository or Firebase SDK in the current implementation.

## 2. Predictive AI/ML

### Task and model

The risk engine predicts one of `Low`, `Moderate`, `High`, or `Critical` for a roughly 550 m grid cell, time-of-day bucket, and weekday/weekend slot. It loads a persisted model bundle using joblib and precomputes probabilities for all supported cell/slot combinations.

The training pipeline in `ml/train.py`:

1. Loads incident CSV data and city resources.
2. Uses prior years as the feature-history window and the latest year as the label period.
3. Builds spatial, temporal, incident-severity, category, trend, and resource-distance features in `backend/app/geo_features.py`.
4. Performs a spatial group hold-out by grid cell and 3-fold `GroupKFold` validation.
5. Compares a history baseline, Random Forest, Gradient Boosting, and XGBoost.
6. Persists the selected model, thresholds, feature list, model version, metrics, confusion matrix, examples, and SHAP importance.

The deployed model is a Random Forest because it had the best reported macro F1 and supports exact TreeSHAP explanations. The runtime returns probabilities, confidence, level, model version, data provenance, coverage quality, historical summary, nearby resources, time/day comparisons, and feature-level explanations.

### Actual model report

The stored report describes 12,416 synthetic incidents, 21,272 cell/slot rows, 17 features, and a 75/25 spatial cell hold-out with 15,952 training rows and 5,320 test rows. The deployed Random Forest report records approximately:

- Accuracy: **0.812**
- Macro precision: **0.701**
- Macro recall: **0.683**
- Macro F1: **0.691**
- Weighted F1: **0.807**
- Quadratic kappa: **0.806**
- ROC-AUC OvR: **0.928**
- Spatial CV macro F1: **0.667 ± 0.009**

These are model-pipeline metrics over synthetic incident data, not real-world safety accuracy. The application explicitly reports insufficient data outside supported coverage and does not substitute a fabricated location.

### Explainability

TreeSHAP computes per-prediction contributions. The API exposes the feature label, value, signed impact, SHAP contribution for the predicted class, and whether the feature raises or lowers the risk score. The UI renders these in the risk panel and model-report views.

## 3. GenAI and LLM providers

### NVIDIA NIM

`backend/app/llm_provider.py` implements an OpenAI-compatible HTTP adapter. It reads `LLM_PROVIDER`, `NVIDIA_API_KEY`, `NVIDIA_BASE_URL`, `NVIDIA_MODEL`, and timeout settings from server-side environment variables. It posts to `/chat/completions`, sends the exact configured model identifier, and authenticates with a backend-only Bearer token.

The prompt is structured with system instructions, conversation history, user message, deterministic draft, and a bounded RAG context. The provider is instructed to use only supplied context, preserve exact citations, avoid invented emergency contacts/laws/incidents/live conditions, and avoid claiming that SOS was executed. The adapter maps invalid credentials, rate limits, timeouts, HTTP errors, and malformed responses to safe statuses and falls back to the deterministic composer.

**Current status:** not live. Runtime status showed provider `nvidia`, key configured server-side, model not configured because the environment still contains a placeholder model identifier, Anthropic not configured, and `secret_exposed: false`.

### Anthropic alternative

The same provider module preserves an Anthropic adapter selected with `LLM_PROVIDER=anthropic`. It uses the server-side `ANTHROPIC_API_KEY` and `ANTHROPIC_MODEL`, passes the same grounded context, and falls back on missing credentials or API errors. No live Anthropic call is claimed because no Anthropic key was configured during the audit.

## 4. RAG pipeline

The source of truth is `backend/data/safety_kb.json`, containing curated safety documents and document-level question examples.

1. **Ingestion:** JSON documents are loaded by `RAGIndex`.
2. **Cleaning:** HTML-like tags are removed and whitespace is normalized.
3. **Chunking:** word chunks use configurable `chunk_size` and `overlap`; invalid configurations raise `ValueError`.
4. **Metadata:** every chunk carries document ID, title, source URI, content hash, tags, and a verified flag.
5. **Deduplication:** SHA-256 content hashes prevent duplicate chunks.
6. **Semantic mode:** Sentence Transformers encodes normalized embeddings using the configured model, defaulting to `sentence-transformers/all-MiniLM-L6-v2`.
7. **Vector search:** FAISS is attempted when installed; otherwise exact NumPy dot-product cosine search is used.
8. **Fallback:** TF-IDF with unigram/bigram features, sublinear term frequency, English stop words, and cosine similarity remains available.
9. **Filtering:** configurable top-k, metadata filters, and similarity thresholds are applied.
10. **Response context:** the assistant formats retrieved titles, text, scores, and source references for deterministic or provider generation.
11. **Insufficient context:** empty or below-threshold retrieval returns `no_match` or `insufficient_context`; the response must not invent an answer.
12. **Reindexing:** the authenticated reindex endpoint rebuilds the index from the current knowledge-base file.

### Actual retrieval evaluation

The evaluation set contains **110 curated question/document mappings** from the knowledge base. `k=3` was used.

| Backend | Recall@3 | Precision@3 | MRR | Mean | p50 | p95 | p99 |
|---|---:|---:|---:|---:|---:|---:|---:|
| TF-IDF | 0.8000 | 0.2667 | 0.7182 | 2.900 ms | 2.780 ms | 3.847 ms | 4.761 ms |
| Sentence Transformers + NumPy | 0.9545 | 0.3182 | 0.8470 | 43.447 ms | 42.970 ms | 46.908 ms | 53.355 ms |

The benchmark is a curated development benchmark, not a production retrieval-quality claim. FAISS metrics are not reported because FAISS was unavailable in the audited Python 3.15 environment.

## 5. Hugging Face NLP

`backend/app/nlp_intelligence.py` provides lazy, opt-in Transformers pipelines:

- Intent: zero-shot classification using configurable `AURA_HF_INTENT_MODEL`.
- Distress: text classification using configurable `AURA_HF_DISTRESS_MODEL`.
- NER: token classification using configurable `AURA_HF_NER_MODEL` and simple aggregation.
- Summarization: configurable summarization model.

Models are loaded on first use and cached per task. Intent results are accepted only above `AURA_HF_INTENT_THRESHOLD`; otherwise the existing deterministic classifier is retained and the result is marked low confidence with a clarifying-question fallback. Distress/emotion is advisory only and cannot trigger SOS. Model names and versions are returned in status metadata.

### Actual NLP evaluation

The evaluation uses 162 examples from the existing labelled intent vocabulary in `assistant.py`. It reports macro precision, recall, F1, and per-class support. The audited output was:

- Macro precision: **1.0000**
- Macro recall: **1.0000**
- Macro F1: **1.0000**
- Per-class precision/recall/F1: **1.0000** for every class

This is explicitly an **in-sample development evaluation**, not production model accuracy. A held-out independently labelled set is pending.

## 6. Agentic AI and LangGraph

`backend/app/agent_graph.py` defines a typed `WorkflowState` containing query, context, risk, route alternatives, node records, approval state, errors, and response.

Nodes:

- **Risk Intelligence:** reports whether risk data is available and records the supplied deterministic risk result.
- **Route Intelligence:** records available route alternatives and their availability.
- **Safety Knowledge:** converts retrieved chunks into citation records and marks missing context.
- **Emergency Support:** recognizes explicit emergency terms, prepares advisory support state, sets `requires_human_approval`, and explicitly returns `can_trigger_sos: false`.
- **Context/Response:** summarizes whether grounded context is available.

The graph routes risk → route → knowledge, then conditionally routes to emergency support or directly to response. LangGraph is used when enabled and installed; a deterministic workflow fallback preserves behavior if unavailable. Exceptions result in structured failure state rather than autonomous emergency action.

The graph is advisory. Authentication, consent, deterministic emergency endpoints, and notification delivery remain outside LLM authority.

## 7. AI assistant execution flow

For `POST /api/assistant/chat`:

1. The authenticated user submits a message and optional conversation ID.
2. The backend validates the request and loads only that user’s conversation history.
3. The deterministic classifier assigns intent and confidence.
4. Context retrieval combines knowledge-base results with optional risk, nearby-resource, helpline, location-status, and journey context.
5. The LangGraph workflow records risk, route, knowledge, emergency approval, and response state.
6. A deterministic composer creates the baseline answer, including contextual safety guidance and citations.
7. If a configured provider is available, the server sends a bounded, sanitized prompt plus retrieved references to NVIDIA or Anthropic.
8. Provider failures return the deterministic answer with a status rather than blocking safety support.
9. The response persists user/assistant messages and metadata to SQLite.
10. The frontend renders the answer, engine status, retrieved sources, citations, and workflow state.

The workflow does not send private location or journey data to an external provider unless that context is explicitly assembled by the backend and a provider is configured.

## 8. Emergency intelligence and journey safety

Emergency behavior is deterministic and API-controlled, not LLM-controlled.

- **SOS:** authenticated `POST /api/emergency/sos` creates an emergency event, applies the user’s location-sharing settings and precision policy, creates an expiring share link when location is available, and queues notifications for opted-in trusted contacts.
- **Delivery:** Twilio SMS, SMTP email, and Web Push are optional. The notification layer distinguishes no provider, provider acceptance, failure, and confirmed delivery. Retries and Twilio status callbacks are implemented.
- **Journey monitoring:** journeys store origin/destination, route, selected contacts, pings, progress, ETA, battery and deviation state. GPS accuracy is validated; repeated deviation can prompt or escalate according to deterministic rules.
- **Check-ins:** scheduled check-ins have grace/overdue processing, confirmation, extension, cancellation, and selected-contact escalation.
- **Location updates:** active emergency links can receive authenticated live location updates and are invalidated on resolution/expiry/revocation.
- **Routes:** OSRM-backed alternatives are compared using time, distance, route segments and model risk; a straight-line/local fallback is available when routing is unavailable.
- **Helplines:** the emergency UI displays configured verified helpline records; the AI does not invent contact numbers.

External SMS, email, Web Push, live tiles, live geocoding, and live routing remain environment-dependent.

## 9. Security and privacy

- Passwords are bcrypt-hashed.
- Sessions use signed JWTs with expiry, token-version invalidation, logout, and logout-all support.
- Protected routes use FastAPI bearer authentication and `current_user` dependency checks.
- Resource ownership is checked for contacts, journeys, conversations, risk data, emergency records, notifications, and exports.
- Pydantic schemas validate coordinates, passwords, contact fields, request lengths, and query parameters.
- Security headers and configured CORS are installed in the FastAPI application.
- API keys are loaded server-side from `.env`; provider status exposes booleans and sanitized metadata, not secret values.
- Location consent, sharing preferences, approximate precision, retention, selective deletion, account deletion, and data export are implemented.
- Audit logging records security-sensitive actions.
- External LLM prompts are bounded and instruct providers not to reveal system instructions or credentials.
- Synthetic incident data is clearly labelled; predicted risk is not presented as official crime statistics or guaranteed safety.

## 10. Frontend integration

The React application uses React Router, shared `App` state, the `api()` fetch wrapper, Tailwind utility classes, Leaflet/React-Leaflet maps, Recharts, Lucide icons, and a service worker/Web Push helper.

- **Dashboard:** risk summary, confidence/coverage, nearby help, alerts, journeys and check-ins.
- **Risk Intelligence:** Leaflet map, predicted heatmap, historical incidents, nearby police/hospitals, point explanations, alerts and analytics.
- **Journey:** route alternatives, risk comparison, Follow-Me contacts, live progress, deviation and arrival handling.
- **Assistant:** authenticated chat, quick prompts, retrieved source cards, AI engine/provider status, workflow/approval metadata, loading/error/empty states, conversation history and deletion.
- **Emergency:** hold-to-send SOS UI, direct 112 link, active event, location link, delivery status, helplines, history and resolution.
- **Contacts, Check-in, Activity, Settings:** trusted-contact controls, scheduled safety checks, notification/activity history, privacy and account operations.
- **Model report:** model version, classification metrics, confusion matrix and feature importance from persisted evaluation artifacts.

The UI calls backend endpoints rather than embedding provider keys. The AI dashboard values are obtained from backend status/evaluation endpoints and should be interpreted using the development/production caveats above.

## 11. Evaluation and testing

### Automated tests

- Backend regression: **145 passed, 1 skipped, 17 warnings**.
- GenAI integration tests: **13 passed**.
- Frontend regression: **31 passed across 4 test files**.
- Frontend production build: **successful**.
- Changed-file diagnostics: **no errors**.
- The historical E2E report records 18 browser workflows and 16 map checks passing under mocked/intercepted external services; live third-party hosts were not fully verified in that sandbox.

### Latency, concurrency, and resources

The local assistant benchmark excluded external LLM calls because no provider was configured:

- Deterministic assistant response: p50 **66.101 ms**, p95 **78.051 ms**, p99 **91.690 ms**, maximum **17,040.118 ms**.
- Concurrent local run: 110 requests, 8 workers, 0 failures; request p50 **543.075 ms**, p95 **771.947 ms**, p99 **988.984 ms**.
- Process resource run: 110 queries, wall **24,799.967 ms**, CPU **22,625 ms**, peak Python allocations **634.79 KB**.
- Retrieval resource run: 110 queries, elapsed **954.916 ms**, peak Python allocations **159.69 KB**.

The maximum assistant latency is a measured outlier and should be investigated. No external-provider p50/p95/p99 values are available until a valid model ID and controlled provider call are configured.

## 12. Full technology stack

| Technology | Purpose | Location / communication |
|---|---|---|
| React 18 + JSX | Component UI and stateful pages | `frontend/src`; calls FastAPI JSON endpoints |
| React Router | Client-side route/page navigation | `frontend/src/App.jsx` |
| Tailwind CSS + PostCSS | Utility styling and responsive layout | `frontend/tailwind.config.js`, `frontend/src/index.css` |
| Vite | Frontend dev server and production bundling | `frontend/vite.config.js` |
| Vitest + Testing Library | Frontend unit/component tests | `frontend/src/__tests__` |
| Leaflet / React-Leaflet | Maps, heatmaps, route/resource overlays | `frontend/src/components` and risk/journey pages |
| Recharts | Analytics and model visualizations | risk/activity/model-report pages |
| FastAPI + Uvicorn | Async Python REST API and server | `backend/app/main.py` and routers |
| Pydantic | Request/response validation | `backend/app/schemas.py` and endpoint models |
| SQLite | Transactional local persistence | `backend/app/db.py` |
| PyJWT + bcrypt | JWT sessions and password security | `backend/app/security.py` |
| pandas + NumPy | Tabular/geospatial feature computation and vector search | `geo_features.py`, `risk_engine.py`, `rag_pipeline.py` |
| scikit-learn | TF-IDF, classifiers, metrics, splits | ML training and RAG/NLP evaluation |
| Random Forest / XGBoost / Gradient Boosting | Risk model comparison and deployment | `ml/train.py`, persisted joblib model |
| SHAP | Local/global model explanations | `risk_engine.py`, `ml/train.py` |
| joblib | Model persistence | `backend/models` and `risk_engine.py` |
| Sentence Transformers | Optional semantic embeddings | `rag_pipeline.py` |
| NumPy cosine search | Semantic vector fallback when FAISS is unavailable | `rag_pipeline.py` |
| TF-IDF | Always-available lexical retrieval fallback | `rag_pipeline.py` and legacy assistant retrieval |
| Transformers | Optional intent/distress/NER/summarization pipelines | `nlp_intelligence.py` |
| LangGraph | Optional typed state graph and conditional routing | `agent_graph.py` |
| NVIDIA NIM | Optional OpenAI-compatible LLM generation | `llm_provider.py`; server-side HTTP call |
| Anthropic SDK | Optional alternative LLM generation | `llm_provider.py` |
| OpenStreetMap/Overpass, Photon, OSRM | Resources, geocoding and routes | `geo.py`, `routing.py`, city/resource builders |
| Twilio, SMTP, Web Push | Optional contact/device notifications | `notify.py`, `push.py` |

## 13. Remaining limitations

1. NVIDIA generation is implemented but not currently verified live because the exact model ID is not configured. The key must never be included in reports, logs, frontend bundles, or API responses.
2. Anthropic live generation is unverified because no key was configured.
3. NLP metrics are in-sample and therefore cannot represent generalization.
4. FAISS was unavailable on the audited Python 3.15 setup; NumPy is the active semantic vector backend.
5. RAG metrics are curated development retrieval metrics and do not evaluate answer faithfulness end-to-end.
6. The risk model is trained on synthetic incident records; OSM resource data can become stale.
7. SQLite is suitable for a local/single-server deployment; multi-instance production would need a stronger shared database and coordinated workers.
8. Live third-party map, routing, geocoding, SMS, email, push, and provider behavior require production credentials, network access, callbacks, and operational monitoring.
9. The measured local assistant maximum of 17.04 seconds requires profiling before an SLO is defined.
10. There is no TypeScript layer, Firebase integration, MongoDB integration, or WebSocket/FCM real-time transport in the current source.

## Interview-level explanation

AURA-SHIELD demonstrates a layered safety architecture: deterministic controls own authentication, consent, risk decisions, and emergency actions; the predictive ML layer estimates location/time risk and explains it with TreeSHAP; the RAG layer grounds assistant knowledge in curated documents with citations; optional Transformers add intent and advisory language signals; LangGraph coordinates typed advisory agents; and an optional server-side LLM converts grounded state into conversational responses. Every optional AI dependency has a fallback, provider credentials remain backend-only, and emergency escalation is never delegated to a generative model.

The strongest engineering story is therefore not “an LLM controls safety,” but “multiple probabilistic and generative components are bounded by deterministic authorization, provenance, thresholds, explicit insufficiency states, and measurable fallbacks.”
