"""Reproducible local AI validation report.

By default this performs no external model call. Use ``--llm`` only when the
selected provider is configured and an actual latency measurement is desired.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import sys
import time
import tracemalloc
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.agent_graph import run_workflow
from app.assistant import classify, compose_reply, retrieve_context, llm_reply
from app.llm_provider import provider_name, provider_status
from app.nlp_intelligence import evaluate_nlp
from app.rag_pipeline import evaluate_resource_utilization, evaluate_retrieval, rag_index, retrieval_evaluation_cases


def percentiles(values):
    out = {name: round(float(np.percentile(values, p)), 3) for name, p in (("p50", 50), ("p95", 95), ("p99", 99))}
    out["max"] = round(float(max(values)), 3)
    return out


def assistant_response_once(query: str) -> float:
    started = time.perf_counter()
    intent, confidence = classify(query)
    context = retrieve_context(query, (intent, confidence), None, None)
    workflow = run_workflow(query, context=context, risk=None)
    context["agent_workflow"] = {"workflow": workflow["workflow"], "implementation": workflow["implementation"],
                                  "nodes": workflow["nodes"], "requires_human_approval": workflow["requires_human_approval"]}
    compose_reply(intent, context)
    return (time.perf_counter() - started) * 1000


def measure_assistant_latency() -> dict:
    latencies = [assistant_response_once(query) for query, _ in retrieval_evaluation_cases()]
    return {"cases": len(latencies), "latency_ms": percentiles(latencies),
            "mean_ms": round(float(np.mean(latencies)), 3),
            "provider_call": "not included; deterministic response path only"}


def measure_concurrency(workers: int = 8) -> dict:
    queries = [query for query, _ in retrieval_evaluation_cases()]
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(assistant_response_once, query) for query in queries]
        latencies, failures = [], 0
        for future in futures:
            try:
                latencies.append(future.result())
            except Exception:
                failures += 1
    return {"requests": len(queries), "workers": workers, "failures": failures,
            "wall_ms": round((time.perf_counter() - started) * 1000, 3),
            "latency_ms": percentiles(latencies) if latencies else None}


def measure_process_resources() -> dict:
    queries = [query for query, _ in retrieval_evaluation_cases()]
    tracemalloc.start()
    wall_start, cpu_start = time.perf_counter(), time.process_time()
    for query in queries:
        assistant_response_once(query)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return {"queries": len(queries), "wall_ms": round((time.perf_counter() - wall_start) * 1000, 3),
            "cpu_ms": round((time.process_time() - cpu_start) * 1000, 3),
            "peak_python_allocations_kb": round(peak / 1024, 2)}


def measure_llm(run: bool) -> dict:
    status = provider_status()
    if not status.get("configured"):
        return {"provider": provider_name(), "status": "not_configured", "latency_ms": None,
                "reason": status.get("reason")}
    if not run:
        return {"provider": provider_name(), "status": "configured_not_run", "latency_ms": None,
                "note": "Pass --llm to make one external call."}
    intent, confidence = classify("someone is following me")
    context = retrieve_context("someone is following me", (intent, confidence), None, None)
    started = time.perf_counter()
    text, result_status = llm_reply("What should I do if I feel unsafe walking home?", [], "unsafe", context,
                                    ("Use verified guidance only.", []))
    return {"provider": provider_name(), "status": result_status,
            "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            "response_chars": len(text or "")}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--llm", action="store_true", help="make one Anthropic request when configured")
    args = parser.parse_args()
    print(json.dumps({"retrieval": evaluate_retrieval(), "nlp": evaluate_nlp(classify),
                      "resource_utilization": evaluate_resource_utilization(),
                      "assistant_response": measure_assistant_latency(),
                      "concurrency": measure_concurrency(),
                      "process_resources": measure_process_resources(),
                      "llm": measure_llm(args.llm)}, indent=2))


if __name__ == "__main__":
    main()
