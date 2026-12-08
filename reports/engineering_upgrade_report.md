# AURA-SHIELD Engineering Upgrade Report

**Date:** 2026-12-07  
**Scope:** ML evaluation/MLOps, RAG evaluation, agent observability, security hardening, performance tooling, and deployment scaffolding.  
**Architecture preserved:** FastAPI, React JSX, SQLite, existing deterministic safety controls, RAG/Hugging Face/LangGraph/NVIDIA integrations.

## Implemented

### ML engineering

- Added PR-AUC (one-vs-rest macro), Brier score, and 10-bin top-class calibration error to `ml/train.py`.
- Preserved spatial hold-out and 3-fold spatial `GroupKFold` validation.
- Preserved Random Forest, Gradient Boosting, XGBoost comparison, confusion matrix, SHAP explanations, model version, and joblib persistence.
- Added optional MLflow experiment logging. Training remains functional without MLflow and records `mlflow_not_installed` rather than fabricating a run.
- Reran the full training pipeline. Persisted model version: `2.0.202612070938-rf-147957`.

Actual deployed Random Forest results from the spatial hold-out:

| Metric | Result |
|---|---:|
| Accuracy | 0.8124 |
| Macro F1 | 0.6913 |
| ROC-AUC OvR macro | 0.9280 |
| PR-AUC OvR macro | 0.7316 |
| Brier score macro | 0.06635 |
| Calibration error | 0.05215 |
| Spatial CV macro F1 | 0.667 ± 0.009 |

The source incident dataset is synthetic; these are pipeline/model evaluation results, not real-world safety accuracy.

### RAG evaluation

- Retained TF-IDF, Sentence Transformers, NumPy vector search, optional FAISS, configurable chunking, metadata, thresholds, citations, and reindexing.
- Added nDCG@K to the existing retrieval evaluation.
- Added deterministic citation verification against retrieved document IDs, titles, and sources.
- Added lexical context-support screening with an explicit label that it is **not factual faithfulness verification**.
- Existing knowledge-base benchmark contains 110 curated question/document mappings.

Latest local TF-IDF measurements (`k=3`):

- Recall@3: **0.8000**
- Precision@3: **0.2667**
- MRR: **0.7182**
- nDCG@3: **0.7392**
- Retrieval latency: p50 **0.420 ms**, p95 **0.951 ms**, p99 **1.663 ms**, max **3.020 ms**

This is a curated development benchmark. No claim is made that lexical overlap alone proves answer faithfulness.

### Agentic AI observability

- Added workflow `trace_id`.
- Added per-agent `latency_ms`, `tool_calls`, and node status fields.
- Added workflow total latency and retry count.
- Added bounded retries for pure advisory LangGraph execution, with deterministic fallback after failure.
- Preserved human approval for emergency branches and explicit `can_trigger_sos: false` behavior.
- No agent can trigger SOS, bypass authentication, or bypass consent.

### Security hardening

- Added dependency-free per-process API rate limiting with `AURA_RATE_LIMIT_PER_MINUTE` and `Retry-After` responses.
- Added provider-side prompt-injection blocking for common instruction override, system-prompt disclosure, credential disclosure, and authorization-bypass patterns.
- Preserved server-only provider secrets, sanitized provider-status responses, JWT validation, bcrypt passwords, ownership checks, input validation, and location-consent controls.

Role-based authorization remains a limitation: the current product has authenticated user ownership controls but no separate admin/operator role model.

### Performance and DevOps

- Added `locustfile.py` for real endpoint load testing. It measures health/config endpoints by default and authenticated assistant intelligence when a test account is supplied.
- Added Dockerfile with Node frontend build stage and Python FastAPI runtime stage.
- Added `docker-compose.yml` with persistent SQLite volume and environment-file configuration.
- Added `.dockerignore` to exclude credentials, databases, virtual environments, and generated artifacts.
- Added GitHub Actions CI for backend tests, frontend tests/build, and Python compilation.
- Added optional `backend/requirements-dev.txt` for MLflow and Locust.

### Executed follow-up validation

- MLflow experiment `aura-shield-risk-validation`: **3 real runs** with tracked accuracy, ROC-AUC, PR-AUC, Brier,
  calibration, precision, recall, F1, and kappa metrics.
- Locust 2.48.0 run: 10 users, 5 users/second ramp, 20 seconds, **268 requests, 0 failures**. Aggregated latency:
  p50 **3 ms**, p95 **7 ms**, p99 **71 ms**, max **290 ms**. The run covered live health/config paths.
- Spatial weak-class investigation: Moderate is weakest with precision **0.509**, recall **0.441**, F1 **0.473**;
  its 922 test examples are frequently confused with Low (426) and High (88). High has F1 **0.626** and is also
  confused with Moderate (100) and Critical (29).
- Human-review packet: `ml/prepare_rag_human_review.py` generated 110 JSONL cases at
  `reports/rag_human_review.jsonl`. Reviewer faithfulness/citation fields are blank by design.

### Deeper authenticated Locust scenarios

Separate tagged runs used a dedicated test account and did not call SOS or journey mutation endpoints:

| Scenario | Requests | Failures | p50 | p95 | p99 | Max |
|---|---:|---:|---:|---:|---:|---:|
| Risk point | 7 | 0 | 5,900 ms | 7,081 ms | 7,081 ms | 7,081 ms |
| Risk analyze | 3 | 0 | 4,200 ms | 5,868 ms | 5,868 ms | 5,868 ms |
| RAG resources | 124 | 0 | 44 ms | 110 ms | 230 ms | 770 ms |
| Assistant workflow | 8 | 0 | 140 ms | 200 ms | 200 ms | 200 ms |
| NVIDIA assistant chat | 7 | 0 | 3,400 ms | 8,158 ms | 8,158 ms | 8,158 ms |

Login requests were reported separately by Locust and are excluded from the workflow rows. The risk endpoint
latency is consistent with explainability work on the request path; assistant chat includes external NVIDIA latency.

### Moderate-class SHAP investigation

`ml/analyze_weak_class.py` refit a fresh Random Forest on training cells only, evaluated the 5,320-row spatial
hold-out, and computed Moderate-specific SHAP values for 300 held-out Moderate rows. The largest mean absolute
Moderate-class SHAP features were:

| Feature | Mean absolute SHAP |
|---|---:|
| `hist_neigh3_slot` | 0.082519 |
| `hist_neigh5_all` | 0.075466 |
| `hist_cell_all` | 0.025132 |
| `bucket_idx` | 0.023754 |
| `hist_cell_slot` | 0.013645 |

The Moderate confusion transitions were Low **426**, correctly Moderate **407**, High **88**, and Critical **1**.
This indicates boundary overlap driven primarily by local historical density and time-slot features; it does not by
itself justify retraining or changing safety thresholds.

## Test results

- Focused GenAI/agent/RAG/security tests: **15 passed**.
- Focused audit/emergency/notification tests: included in **26 passed** focused run.
- Full backend regression: **147 passed, 1 skipped, 17 warnings**.
- Full frontend regression: **31 passed across 4 files**.
- Changed Python files: Pylance diagnostics reported **no errors**.
- ML training/evaluation: completed successfully in **107 seconds**.
- Concurrent local assistant evaluation: **110 requests, 8 workers, 0 failures**.

The first frontend invocation through `npm.ps1` was blocked by the local PowerShell execution policy; rerunning via `npm.cmd` completed successfully. This was an environment wrapper issue, not a test failure.

## Actual local performance measurements

The deterministic assistant benchmark excludes external LLM calls; the separate provider-enabled call below measures the selected NVIDIA provider independently:

- Assistant response p50 **11.417 ms**, p95 **17.347 ms**, p99 **49.026 ms**, max **5,871.843 ms**.
- Concurrent response p50 **82.410 ms**, p95 **194.981 ms**, p99 **232.036 ms**, max **282.687 ms**.
- Process resource run: 110 queries, wall **4,130.852 ms**, CPU **3,921.875 ms**, peak Python allocations **631.36 KB**.
- Retrieval resource run: 110 queries, elapsed **264.034 ms**, peak Python allocations **159.69 KB**.

These are local process measurements, not production capacity or an external provider SLO. The max assistant outlier requires profiling.

## Modified and added files

- `ml/train.py` — PR-AUC, calibration/Brier metrics, optional MLflow logging, report output.
- `backend/app/rag_pipeline.py` — nDCG, citation verification, lexical grounding screening.
- `backend/app/agent_graph.py` — trace IDs, node latency/tool fields, bounded retries.
- `backend/app/main.py` — API rate limiting middleware.
- `backend/app/llm_provider.py` — prompt-injection blocking before provider calls.
- `backend/tests/test_genai_integration.py` — nDCG, citation, trace, and injection tests.
- `backend/requirements-dev.txt` — optional MLflow/Locust tooling.
- `Dockerfile`, `docker-compose.yml`, `.dockerignore` — container deployment.
- `.github/workflows/ci.yml` — CI checks.
- `locustfile.py` — load profile.
- `ml/analyze_weak_class.py` — training-only spatial weak-class and Moderate SHAP analysis.
- `ml/prepare_rag_human_review.py` — blank-label human review packet generator.
- `backend/.env.example`, `README.md` — configuration and operational documentation.
- `backend/models/metrics.json`, `reports/model_evaluation.md` — regenerated ML metrics/report.

## Not yet verified / limitations

1. MLflow is implemented and a local experiment with 3 runs was created; no centralized MLflow server was configured.
2. Locust now covered authenticated risk, RAG, workflow, and NVIDIA chat paths with a dedicated test account; broader
   journey-tracking and multi-user journey lifecycle load remains unmeasured.
3. Docker build and Compose startup remain blocked because the Docker CLI/daemon is not installed in this environment.
4. GitHub Actions was not executed locally; the workflow will run in GitHub.
5. Anthropic live inference remains unverified because no Anthropic key is configured. NVIDIA live inference was subsequently verified with the configured Nemotron model: status `ok:nvidia`, measured latency **1,245.283 ms**, and response length **564 characters**. The call used the assistant's retrieved-context path; response content and credentials were not written to the report.
6. No production-grade shared rate limiter exists for multi-instance deployments; use an API gateway/Redis-backed limiter there.
7. The current authentication model is user-level ownership, not full RBAC.
8. Citation verification checks attribution integrity, and lexical grounding checks token overlap; neither replaces human/LLM fact verification.
9. NLP evaluation remains in-sample over the existing 162 labelled intent examples. A held-out independently labelled corpus is still required.
10. FAISS was unavailable in the Python 3.15 environment; semantic search uses NumPy vector search when enabled.

No Firebase, MongoDB, mock safety facts, fabricated provider call, fabricated MLflow run, or autonomous SOS behavior was introduced.

## Risk-engine hot-path optimization (2026-12-07)

### Implemented

- `RiskEngine.historical_summary` now applies a conservative spherical bounding box before calculating exact Haversine distances. The box clamps latitude at the poles, includes every longitude when a radius reaches a pole, handles antimeridian wraparound, and retains the existing `distance <= radius_km` final filter and summary aggregation.
- `RiskEngine.nearby` calculates exact distances, filters to the existing radius, and sorts only the in-radius indices. The original NumPy distance sort, resource iteration, duplicate-name handling, and output rounding remain in place for those candidates.
- Added comparison coverage for old and optimized summary/resource outputs, pole and dateline boundaries, empty results, equal distances, radius edges, and prediction/SHAP response fields. The existing `_explain_cached` implementation was preserved.

### Performance validation

The local profile used the project `.venv` (Python 3.15.2; NumPy 2.5.5; pandas 3.1.2; SHAP available), the same 12,416 incident rows and 1,263 resources, and 256 identical location requests for each before/after hot-path comparison. “Before” calls used equivalent copies of the previous full-scan/full-sort implementations. Latencies are per operation in milliseconds:

| Component | Before p50 / p95 / p99 | Optimized p50 / p95 / p99 |
|---|---:|---:|
| Historical summary | 3.431 / 5.938 / 9.814 | 3.043 / 7.423 / 9.579 |
| Nearby resources | 0.149 / 0.173 / 0.316 | 0.096 / 0.120 / 0.353 |

The medians were lower in this run (about 11% for summaries and 36% for resource lookup). Tail latency was mixed, especially at p99 for resources; these local timings do not establish a general or production performance gain. The bounding-box regression test also confirms fewer exact distance calculations on a sparse fixture.

SHAP was measured separately on the same loaded model and feature row. Uncached explanation latency was p50 **246.345 ms**, p95 **563.155 ms**, p99 **604.968 ms**; repeated cached lookups were p50 **0.002 ms**, p95 **0.005 ms**, p99 **0.005 ms**. SHAP behavior/cache code was not changed by this optimization. These timings are local observations, not a before/after SHAP improvement claim.

### Validation and limitations

- Focused hot-path, SHAP-cache, prediction, and geo tests: **9 passed**.
- Full backend suite: **154 passed, 1 skipped, 2 failed**. Both failures are environment/configuration assertions in `backend/tests/test_api.py`: the project-local `backend/.env` is loaded with an Anthropic key configured, while those tests expect the provider to be unconfigured; one request consequently returned `error:ConnectError`. No dependency was installed or modified for this work.
- Prediction, explanation, historical summary, resource ordering, coverage, and time/day response fields matched between legacy hot-path references and optimized calls on the regression fixture. Emergency/SOS controls and response schemas were not changed.

### Files changed for this optimization

- `backend/app/risk_engine.py` — bounding-box prefilter and in-radius-only resource sorting; existing SHAP cache retained.
- `backend/tests/test_risk_hotpaths.py` — legacy-output and boundary regression tests.
- `reports/engineering_upgrade_report.md` — this implementation, measurement, and test record.
