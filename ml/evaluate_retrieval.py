"""Run the small, reproducible retrieval smoke evaluation used by the API."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.rag_pipeline import evaluate_retrieval


if __name__ == "__main__":
    import json
    print(json.dumps(evaluate_retrieval(), indent=2))
