"""Analyze weak risk classes on the same spatial hold-out used for training.

This fits a fresh Random Forest on training cells only, evaluates held-out cells,
and computes Moderate-class SHAP summaries. It never uses the persisted final
model for the evaluation split, avoiding test leakage.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import confusion_matrix
from sklearn.model_selection import GroupShuffleSplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.geo_features import CITIES, FEATURES, RISK_LEVELS, build_feature_table, city_paths, label_scores  # noqa: E402
from train import fit, make_models  # noqa: E402


def main(city_key: str = "bengaluru") -> dict:
    city = CITIES[city_key]
    data_dir, _, _ = city_paths(ROOT / "backend", city)
    incidents = pd.read_csv(data_dir / "incidents.csv")
    resources = json.loads((data_dir / "resources.json").read_text(encoding="utf-8"))["resources"]
    years = sorted(pd.to_datetime(incidents.incident_date).dt.year.unique())
    label_year = int(years[-1])
    history_years = [y for y in years if y < label_year][-2:]
    history = incidents[pd.to_datetime(incidents.incident_date).dt.year.isin(history_years)]
    future = incidents[pd.to_datetime(incidents.incident_date).dt.year == label_year]
    features = build_feature_table(history, resources, recent_year=history_years[-1], city=city)
    labels = label_scores(future, city)
    features["label_score"] = labels[features.slot, features.row, features.col]
    features = features[features.insufficient == 0].reset_index(drop=True)
    thresholds = [2.8, 8.633333333333331, 23.333333333333332]
    y = np.digitize(features.label_score.to_numpy(), thresholds)
    groups = (features.row * 1000 + features.col).to_numpy()
    train_idx, test_idx = next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=7).split(features, y, groups))
    model = fit("Random Forest", make_models()["Random Forest"], features.loc[train_idx, FEATURES], y[train_idx])
    X_test = features.loc[test_idx, FEATURES]
    y_test = y[test_idx]
    pred = model.predict(X_test)
    cm = confusion_matrix(y_test, pred, labels=range(4)).tolist()
    moderate_mask = y_test == RISK_LEVELS.index("Moderate")
    moderate_predictions = pred[moderate_mask]
    transitions = {RISK_LEVELS[i]: int((moderate_predictions == i).sum()) for i in range(4)}

    import shap
    sample = X_test.loc[moderate_mask].iloc[: min(300, moderate_mask.sum())]
    values = np.asarray(shap.TreeExplainer(model).shap_values(sample))
    if values.ndim == 3 and values.shape[0] == len(sample):
        moderate_values = values[:, 1, :] if values.shape[1] == 4 else values[:, :, 1]
    elif values.ndim == 3:
        moderate_values = values[1]
    else:
        moderate_values = values
    importance = np.abs(moderate_values).mean(axis=0) if len(sample) else np.zeros(len(FEATURES))
    shap_top = [{"feature": feature, "mean_abs_shap_moderate": round(float(score), 6)}
                for feature, score in sorted(zip(FEATURES, importance), key=lambda item: -item[1])]
    result = {
        "city": city.key, "model": "Random Forest", "split": "GroupShuffleSplit spatial hold-out random_state=7",
        "test_rows": int(len(test_idx)), "moderate_test_rows": int(moderate_mask.sum()),
        "moderate_predictions": transitions, "confusion_matrix": cm,
        "moderate_shap_rows": int(len(sample)), "moderate_shap_top": shap_top,
        "note": "Fresh model fit on training cells only; SHAP is class-specific and this is diagnostic, not a retraining result.",
    }
    output = ROOT / "reports" / "weak_class_analysis.json"
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return result


if __name__ == "__main__":
    main()
