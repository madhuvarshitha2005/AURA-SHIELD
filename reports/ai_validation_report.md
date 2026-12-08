# AURA-SHIELD AI Validation Report

> **Configuration update (2026-12-07):** NVIDIA NIM was subsequently configured with model
> `nvidia/nemotron-3.5-super-vl-120b-a12b` and a real provider-enabled evaluation returned `ok:nvidia` in
> **1,245.283 ms**. The original validation below records the earlier pre-configuration state.

**Validation date:** 2026-12-07  
**Application:** AURA-SHIELD backend and frontend  
**Runtime:** Windows, Python 3.15.2, project virtual environment  
**Live status:** Backend started with `run.ps1`; `/api/health` returned `ok`.

## Executive result

The implemented local AI pipeline and safety controls were validated. Retrieval, fallback behavior, NLP evaluation, LangGraph routing, provider error handling, frontend integration, and regression suites passed. A real NVIDIA/Anthropic generation measurement is **not claimed**: the live NVIDIA API key is detected server-side, but `NVIDIA_MODEL` remains a placeholder, and no Anthropic key is configured. The system therefore correctly reports the provider as not configured and does not make an invalid external request.

## Validated architecture

- Query classification → retrieval → context construction → workflow state → grounded provider adapter → response/citations.
- Retrieval backends: TF-IDF fallback; Sentence Transformers embeddings with NumPy vector search; FAISS remains optional.
- Five workflow nodes were exercised independently and through the combined workflow: risk intelligence, route intelligence, safety knowledge, emergency support, and context/response.
- Emergency workflow output is approval-gated. The LangGraph agents do not call SOS, bypass authentication, or bypass consent; deterministic backend logic remains the only controlled action path.
- Provider selection is configuration-driven. NVIDIA uses the OpenAI-compatible `/chat/completions` API; Anthropic remains optional.

## Actual test results

### Backend and frontend regression

- Backend: **145 passed, 1 skipped, 17 warnings**.
- New AI integration tests: **13 passed**.
- Frontend: **31 tests passed across 4 test files**.
- Frontend production build: **succeeded**.
- Editor diagnostics for changed backend, evaluation, and frontend files: **no errors**.

### Retrieval evaluation

The retrieval benchmark uses **110 curated verified question/document mappings** from the safety knowledge base. These are development retrieval metrics, not production quality claims.

| Backend | Recall@3 | Precision@3 | MRR | Mean latency | p50 | p95 | p99 | Max |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| TF-IDF | 0.8000 | 0.2667 | 0.7182 | 2.900 ms | 2.780 ms | 3.847 ms | 4.761 ms | 8.800 ms |
| Sentence Transformers + NumPy | 0.9545 | 0.3182 | 0.8470 | 43.447 ms | 42.970 ms | 46.908 ms | 53.355 ms | not captured |

FAISS was not available in the Python 3.15 environment; semantic retrieval therefore used the NumPy fallback. No FAISS performance is reported.

### NLP evaluation

- Dataset: **162 labelled intent examples** already present in the application’s development training set.
- Macro precision: **1.0000**.
- Macro recall: **1.0000**.
- Macro F1: **1.0000**.
- Per-class precision, recall, and F1: **1.0000 for each evaluated class**.
- This is an **in-sample development evaluation**, not a production accuracy estimate. A held-out, independently labelled dataset is still required.

### Local assistant, concurrency, and resources

The assistant latency benchmark intentionally excluded external LLM calls because the selected provider was not configured. It measured the deterministic local assistant path and workflow.

- Assistant response latency: p50 **66.101 ms**, p95 **78.051 ms**, p99 **91.690 ms**, max **17,040.118 ms**.
- Concurrent benchmark: **110 requests**, **8 workers**, **0 failures**; wall time **7,606.813 ms**; request p50 **543.075 ms**, p95 **771.947 ms**, p99 **988.984 ms**, max **1,397.553 ms**.
- Process/resource run: **110 queries**; wall time **24,799.967 ms**; CPU time **22,625 ms**; peak Python allocations **634.79 KB**.
- Retrieval resource run: **110 queries**; elapsed **954.916 ms**; peak Python allocations **159.69 KB**.

The 17-second assistant maximum is an observed outlier and should be investigated before production latency claims are made.

## Provider and failure validation

Validated without exposing credentials:

- Missing/placeholder NVIDIA configuration returns `not_configured`.
- Provider status reports only configuration booleans and `secret_exposed: false`.
- NVIDIA payload uses the exact configured model and includes retrieved RAG context/citation instructions.
- Mocked provider tests cover invalid credentials (401/403), rate limiting (429), timeout, invalid response, and graceful fallback.
- Anthropic adapter tests verify that retrieved citations and LangGraph state reach the selected provider; missing Anthropic credentials fall back safely.
- LangGraph failure recovery returns a structured error state rather than triggering an emergency action.
- Emergency requests remain approval-gated; no autonomous SOS execution was observed or permitted by the tested workflow.

## Live provider status

The running `/api/config/status` response reported:

- Provider: `nvidia`
- NVIDIA API key configured: `true` (value not logged or returned)
- NVIDIA base URL: `https://integrate.api.nvidia.com/v1`
- NVIDIA model configured: `false` because the environment still contains a placeholder model identifier
- Anthropic configured: `false`
- Secret exposed: `false`

Accordingly, actual NVIDIA generation latency, provider-grounded answer quality, and external concurrent rate-limit behavior remain unmeasured.

## Dashboard provenance

The intelligence dashboard obtains retrieval and evaluation values from backend evaluation functions through the assistant intelligence endpoint. It does not use fabricated constants. Provider status is read from the sanitized configuration endpoint. Metrics shown in the UI should be labelled as development/local measurements until held-out datasets and configured provider calls are available.

## Limitations and recommended next steps

1. Set an exact NVIDIA model ID in `backend/.env`, restart the backend, and run the provider-enabled evaluation command to measure real generation latency and grounded answer behavior. Never include the key in logs, frontend code, reports, or API responses.
2. Add an independently labelled held-out NLP test set and report class imbalance, confusion matrices, and confidence calibration.
3. Review the observed 17-second local assistant outlier and the sklearn parallelization warnings emitted during concurrency testing.
4. Install and validate FAISS in a supported Python environment if FAISS-specific performance is required; retain NumPy and TF-IDF fallbacks.
5. Expand external-service tests only with controlled test credentials and explicit consent/data-isolation checks.

No successful external LLM call, production NLP accuracy, FAISS benchmark, or fabricated safety outcome is reported here.
