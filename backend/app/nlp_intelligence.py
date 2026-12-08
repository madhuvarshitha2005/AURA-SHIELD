"""Opt-in Hugging Face NLP adapters with safe local fallbacks.

Emotion/sentiment is intentionally not used as an emergency decision.  The
existing explicit danger classifier remains the escalation authority.
"""
from __future__ import annotations

import os
from typing import Any


MODEL_CONFIG = {
    "intent": os.getenv("AURA_HF_INTENT_MODEL", "typeform/distilbert-base-uncased-mnli"),
    "distress": os.getenv("AURA_HF_DISTRESS_MODEL", "j-hartmann/emotion-english-distilroberta-base"),
    "ner": os.getenv("AURA_HF_NER_MODEL", "dslim/bert-base-NER"),
    "summarization": os.getenv("AURA_HF_SUMMARY_MODEL", "sshleifer/distilbart-cnn-12-6"),
}
MODEL_VERSIONS = {key: value for key, value in MODEL_CONFIG.items()}


class NLPIntelligence:
    def __init__(self):
        self.enabled = os.getenv("AURA_USE_HUGGINGFACE", "0") == "1"
        self.intent_threshold = float(os.getenv("AURA_HF_INTENT_THRESHOLD", "0.70"))
        self._pipelines: dict[str, Any] = {}
        self.error = None

    def _pipeline(self, task: str):
        if task in self._pipelines:
            return self._pipelines[task]
        if not self.enabled:
            return None
        try:
            from transformers import pipeline
            task_name = {"intent": "zero-shot-classification", "distress": "text-classification",
                          "ner": "token-classification", "summarization": "summarization"}[task]
            kwargs = {"model": MODEL_CONFIG[task]}
            if task == "ner":
                kwargs["aggregation_strategy"] = "simple"
            self._pipelines[task] = pipeline(task_name, **kwargs)
            return self._pipelines[task]
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            return None

    def analyze(self, text: str, fallback_classifier) -> dict[str, Any]:
        intent, confidence = fallback_classifier(text)
        source = "local-existing-classifier"
        classifier = self._pipeline("intent")
        if classifier:
            labels = ["emergency", "unsafe", "travel", "route", "medical", "cyber", "general"]
            try:
                result = classifier(text, labels, multi_label=False)
                if result["scores"][0] >= self.intent_threshold:
                    intent, confidence, source = result["labels"][0], round(float(result["scores"][0]), 3), "huggingface"
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"
        # Distress and sentiment are advisory signals only; never escalate from them alone.
        distress = None
        distress_model = self._pipeline("distress")
        if distress_model:
            try:
                distress = distress_model(text, top_k=1)[0]
            except Exception as exc:
                self.error = f"{type(exc).__name__}: {exc}"
        low_confidence = float(confidence) < self.intent_threshold
        return {"intent": intent, "confidence": round(float(confidence), 3), "source": source,
                "low_confidence": low_confidence,
                "fallback_action": "ask_clarifying_question" if low_confidence else "continue",
                "distress_signal": distress, "model_versions": MODEL_VERSIONS,
                "emergency_authority": "explicit deterministic safety classifier"}

    def status(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "loaded": sorted(self._pipelines), "models": MODEL_CONFIG,
                "model_versions": MODEL_VERSIONS, "intent_threshold": self.intent_threshold,
                "error": self.error, "note": "Distress/emotion is advisory and cannot trigger SOS."}


def evaluate_nlp(fallback_classifier) -> dict[str, Any]:
    """Evaluate against all existing intent-labeled training examples.

    This is an in-sample development evaluation because the labels are the
    assistant's existing training vocabulary; it is not a production accuracy
    estimate.
    """
    from sklearn.metrics import precision_recall_fscore_support

    from .assistant import TRAIN
    cases = [(text, label) for label, examples in TRAIN.items() for text in examples]
    model = NLPIntelligence()
    expected, predicted = zip(*[(label, model.analyze(text, fallback_classifier)["intent"]) for text, label in cases])
    labels = sorted(set(expected))
    precision, recall, f1, support = precision_recall_fscore_support(expected, predicted, labels=labels,
                                                                      average="macro", zero_division=0)
    p, r, f, s = precision_recall_fscore_support(expected, predicted, labels=labels, zero_division=0)
    return {"cases": len(cases), "precision_macro": round(float(precision), 4),
            "recall_macro": round(float(recall), 4), "f1_macro": round(float(f1), 4),
            "per_class": {label: {"precision": round(float(p[i]), 4), "recall": round(float(r[i]), 4),
                                   "f1": round(float(f[i]), 4), "support": int(s[i])}
                          for i, label in enumerate(labels)},
            "source": "local-existing-classifier" if not model.enabled else "huggingface-or-fallback",
            "dataset_source": "backend/app/assistant.py TRAIN intent labels",
            "note": "In-sample development evaluation; not a production accuracy estimate."}


_NLP: NLPIntelligence | None = None


def nlp() -> NLPIntelligence:
    global _NLP
    if _NLP is None:
        _NLP = NLPIntelligence()
    return _NLP
