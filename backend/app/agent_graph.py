"""Safety-bounded agent orchestration with an optional LangGraph runtime.

The node functions are pure advisory steps. The deterministic backend remains
the only authority that can create an SOS event, and every emergency branch is
marked for explicit user approval.
"""
from __future__ import annotations

import os
import time
import uuid
from typing import Any, TypedDict


class WorkflowState(TypedDict, total=False):
    query: str
    context: dict[str, Any]
    risk: dict[str, Any] | None
    route_options: list[dict[str, Any]]
    nodes: list[dict[str, Any]]
    requires_human_approval: bool
    errors: list[str]
    response: str
    trace_id: str
    retries: int


def _record(state: WorkflowState, agent: str, status: str, result: dict[str, Any] | None = None,
            started: float | None = None, tool_calls: list[str] | None = None) -> dict[str, Any]:
    return {"nodes": state.get("nodes", []) + [{"agent": agent, "status": status, "result": result or {},
                                                  "latency_ms": round((time.perf_counter() - started) * 1000, 3)
                                                  if started is not None else None,
                                                  "tool_calls": tool_calls or [],
                                                  "trace_id": state.get("trace_id")} ]}


def _risk_node(state: WorkflowState) -> dict[str, Any]:
    started = time.perf_counter()
    risk = state.get("risk")
    return _record(state, "risk_intelligence", "completed", {"available": bool(risk), "risk": risk or {}}, started)


def _route_node(state: WorkflowState) -> dict[str, Any]:
    started = time.perf_counter()
    options = state.get("route_options", [])
    return _record(state, "route_intelligence", "completed", {"alternatives": len(options), "available": bool(options)}, started)


def _knowledge_node(state: WorkflowState) -> dict[str, Any]:
    started = time.perf_counter()
    sources = state.get("context", {}).get("retrieved", state.get("context", {}).get("results", []))
    return _record(state, "safety_knowledge", "completed" if sources else "insufficient_context",
                   {"citations": [{"id": x.get("id"), "title": x.get("title"), "source": x.get("source")} for x in sources]}, started)


def _emergency_node(state: WorkflowState) -> dict[str, Any]:
    started = time.perf_counter()
    query = state.get("query", "").lower()
    emergency = any(word in query for word in ("emergency", "attack", "help me", "danger"))
    return {**_record(state, "emergency_support", "approval_required" if emergency else "not_applicable",
                      {"prepared": emergency, "can_trigger_sos": False}, started),
            "requires_human_approval": emergency}


def _response_node(state: WorkflowState) -> dict[str, Any]:
    started = time.perf_counter()
    sources = state.get("context", {}).get("retrieved", state.get("context", {}).get("results", []))
    response = "Grounded context is available." if sources else "Insufficient verified context for a grounded answer."
    return {**_record(state, "context_response", "completed", {"summary": response}, started), "response": response}


def _is_emergency(state: WorkflowState) -> str:
    query = state.get("query", "").lower()
    return "emergency" if any(word in query for word in ("emergency", "attack", "help me", "danger")) else "response"


def build_langgraph():
    """Build a compiled LangGraph graph when the optional package is present."""
    if os.getenv("AURA_USE_LANGGRAPH", "1") == "0":
        return None
    try:
        from langgraph.graph import END, START, StateGraph
        graph = StateGraph(WorkflowState)
        graph.add_node("risk_intelligence", _risk_node)
        graph.add_node("route_intelligence", _route_node)
        graph.add_node("safety_knowledge", _knowledge_node)
        graph.add_node("emergency_support", _emergency_node)
        graph.add_node("context_response", _response_node)
        graph.add_edge(START, "risk_intelligence")
        graph.add_edge("risk_intelligence", "route_intelligence")
        graph.add_edge("route_intelligence", "safety_knowledge")
        graph.add_conditional_edges("safety_knowledge", _is_emergency,
                                    {"emergency": "emergency_support", "response": "context_response"})
        graph.add_edge("emergency_support", "context_response")
        graph.add_edge("context_response", END)
        return graph.compile()
    except Exception:
        return None


def graph_status() -> dict[str, Any]:
    try:
        graph = build_langgraph()
    except Exception:
        graph = None
    return {"available": graph is not None, "runtime": "langgraph" if graph is not None else "deterministic-fallback",
            "autonomous_sos": False, "human_approval": True}


def run_workflow(query: str, context: dict[str, Any] | None = None, risk: dict[str, Any] | None = None,
                 route_options: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    started = time.perf_counter()
    trace_id = uuid.uuid4().hex
    initial: WorkflowState = {"query": query, "context": context or {}, "risk": risk,
                              "route_options": route_options or [], "nodes": [], "errors": [],
                              "trace_id": trace_id, "retries": 0}
    max_retries = max(0, min(int(os.getenv("AURA_AGENT_MAX_RETRIES", "1")), 3))
    try:
        graph = build_langgraph()
        state = None
        for attempt in range(max_retries + 1):
            try:
                state = graph.invoke(initial) if graph is not None else None
                break
            except Exception as exc:  # retry only the pure advisory graph
                initial["retries"] = attempt + 1
                initial["errors"] = [f"langgraph:{type(exc).__name__}"]
                if attempt >= max_retries:
                    raise
        if state is None:
            state = initial
            for node in (_risk_node, _route_node, _knowledge_node):
                state.update(node(state))
            state.update(_emergency_node(state))
            state.update(_response_node(state))
    except Exception as exc:
        state = initial
        state["errors"] = [f"langgraph:{type(exc).__name__}"]
        for node in (_risk_node, _route_node, _knowledge_node):
            state.update(node(state))
        state.update(_emergency_node(state))
        state.update(_response_node(state))
    return {"workflow": "aura-safety-v1", "implementation": graph_status()["runtime"], "trace_id": trace_id,
            "response": state.get("response", "Insufficient verified context for a grounded answer."),
            "nodes": state.get("nodes", []), "requires_human_approval": state.get("requires_human_approval", False),
            "errors": state.get("errors", []), "retries": state.get("retries", 0),
            "latency_ms": round((time.perf_counter() - started) * 1000, 3),
            "tool_invocations": [],
            "tool_policy": "No autonomous SOS, auth bypass, or consent bypass."}
