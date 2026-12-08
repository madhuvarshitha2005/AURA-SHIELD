"""Prepare a human-review packet for RAG faithfulness and citation quality.

This script does not assign reviewer labels. It exports the curated questions,
expected document IDs, retrieved context, and blank fields for a reviewer to
complete after inspecting an assistant answer.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.rag_pipeline import rag_index, retrieval_evaluation_cases  # noqa: E402


def prepare(output: Path, limit: int = 110) -> int:
    cases = retrieval_evaluation_cases()[:limit]
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8") as handle:
        for index, (query, expected) in enumerate(cases, start=1):
            result = rag_index().search(query, k=3, threshold=0.0)
            handle.write(json.dumps({
                "case_id": f"rag-{index:03d}",
                "query": query,
                "expected_document_id": expected,
                "retrieved": [{key: item.get(key) for key in ("id", "title", "text", "source", "score")}
                              for item in result["results"]],
                "assistant_answer": "",
                "review": {
                    "answer_faithful_to_context": None,
                    "citation_correct": None,
                    "unsupported_claims": [],
                    "reviewer_notes": "",
                },
            }, ensure_ascii=False) + "\n")
    return len(cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default="reports/rag_human_review.jsonl")
    parser.add_argument("--limit", type=int, default=110)
    args = parser.parse_args()
    print(json.dumps({"output": args.output, "cases": prepare(Path(args.output), args.limit)}))
