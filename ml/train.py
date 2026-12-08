"""
Train, validate & evaluate predictive geographical risk models.

Set-up (temporal, so the model really *predicts*):
  features  <- incidents of 2023-2024  (history window)
  label     <- risk level observed in 2025 (next period), per (grid cell, time slot)
  time slot  = time of day (4) x day type (weekday / weekend)  -> 8 slots

Validation & evaluation:
  * Spatial hold-out TEST set: 25% of grid cells (all their slots) are never seen in training.
  * 3-fold spatial GroupKFold CROSS-VALIDATION on the training cells (mean +/- std macro-F1)
    for every model, so model selection does not rely on a single split.

Models compared: rule baseline (history only), Random Forest, Gradient Boosting, XGBoost.
Deployed: the better of Random Forest / XGBoost by test macro-F1 (both support exact
TreeSHAP for the explainability module).

Outputs:
  backend/models/risk_model.joblib       deployed model + metadata (version, features, thresholds)
  backend/models/metrics.json            evaluation report used by the ML Model Report page
  reports/model_evaluation.md (+ PNGs)   human-readable report
"""
import hashlib
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

import joblib
import matplotlib
import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.metrics import (accuracy_score, classification_report, cohen_kappa_score,
                             confusion_matrix, f1_score, precision_score, recall_score,
                             average_precision_score, brier_score_loss, roc_auc_score)
from sklearn.preprocessing import label_binarize
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.utils.class_weight import compute_sample_weight
from xgboost import XGBClassifier

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.geo_features import (BUCKETS, CITIES, DAY_TYPES, FEATURE_LABELS, FEATURES,  # noqa: E402
                              RISK_LEVELS, build_feature_table, city_paths, label_scores, split_slot)

DATA = ROOT / "backend" / "data"
MODELS = ROOT / "backend" / "models"
REPORTS = ROOT / "reports"
PIPELINE_VERSION = "2.0"


def thresholds_from(scores: np.ndarray):
    """Class cut-offs: Low / Moderate / High / Critical on the positive-score distribution."""
    pos = scores[scores > 0]
    return [float(np.quantile(pos, q)) for q in (0.45, 0.80, 0.95)]


def to_level(scores, th):
    return np.digitize(scores, th)        # 0..3


def make_models():
    return {
        "Random Forest": RandomForestClassifier(n_estimators=300, min_samples_leaf=3,
                                                class_weight="balanced_subsample",
                                                n_jobs=-1, random_state=0),
        "Gradient Boosting": GradientBoostingClassifier(n_estimators=200, learning_rate=0.07,
                                                        max_depth=3, subsample=0.8, random_state=0),
        "XGBoost": XGBClassifier(n_estimators=400, learning_rate=0.05, max_depth=5,
                                 subsample=0.85, colsample_bytree=0.85, min_child_weight=2,
                                 objective="multi:softprob", eval_metric="mlogloss",
                                 random_state=0, n_jobs=-1),
    }


def fit(name, m, X, y):
    if name == "Random Forest":
        m.fit(X, y)
    else:
        m.fit(X, y, sample_weight=compute_sample_weight("balanced", y))
    return m


def scores_for(y_true, pred, proba=None):
    result = {
        "accuracy": accuracy_score(y_true, pred),
        "precision_macro": precision_score(y_true, pred, average="macro", zero_division=0),
        "recall_macro": recall_score(y_true, pred, average="macro", zero_division=0),
        "macro_f1": f1_score(y_true, pred, average="macro"),
        "weighted_f1": f1_score(y_true, pred, average="weighted"),
        "kappa_quadratic": cohen_kappa_score(y_true, pred, weights="quadratic"),
        "roc_auc_ovr": (roc_auc_score(y_true, proba, multi_class="ovr", average="macro")
                        if proba is not None else None),
    }
    if proba is not None:
        classes = np.arange(proba.shape[1])
        y_bin = label_binarize(y_true, classes=classes)
        result["pr_auc_ovr_macro"] = average_precision_score(y_bin, proba, average="macro")
        result["brier_score_macro"] = float(np.mean([
            brier_score_loss((y_true == cls).astype(int), proba[:, cls]) for cls in classes
        ]))
        confidence = np.max(proba, axis=1)
        correct = (np.argmax(proba, axis=1) == y_true).astype(float)
        bins = np.linspace(0.0, 1.0, 11)
        ece = 0.0
        for lo, hi in zip(bins[:-1], bins[1:]):
            mask = (confidence >= lo) & ((confidence < hi) if hi < 1 else (confidence <= hi))
            if np.any(mask):
                ece += float(mask.mean()) * abs(float(confidence[mask].mean()) - float(correct[mask].mean()))
        result["calibration_error"] = ece
    else:
        result.update({"pr_auc_ovr_macro": None, "brier_score_macro": None,
                       "calibration_error": None})
    return result


def log_mlflow(metrics: dict, params: dict, model_name: str, model_version: str) -> str:
    """Best-effort experiment tracking; training remains usable without MLflow."""
    try:
        import mlflow
        mlflow.set_experiment(os.getenv("AURA_MLFLOW_EXPERIMENT", "aura-shield-risk"))
        with mlflow.start_run(run_name=model_version):
            mlflow.log_params({"model": model_name, **params})
            mlflow.log_metrics({k: float(v) for k, v in metrics.items() if isinstance(v, (int, float)) and v is not None})
            mlflow.set_tag("model_version", model_version)
        return "logged"
    except ImportError:
        return "mlflow_not_installed"
    except Exception as exc:  # noqa: BLE001
        return f"mlflow_error:{type(exc).__name__}"


def main(city_key="bengaluru"):
    city = CITIES[city_key]
    DATA, MODELS, REPORTS = city_paths(ROOT / "backend", city)   # noqa: N806
    t0 = time.time()
    MODELS.mkdir(parents=True, exist_ok=True)
    REPORTS.mkdir(parents=True, exist_ok=True)
    csv_path = DATA / "incidents.csv"
    data_hash = hashlib.sha1(csv_path.read_bytes()).hexdigest()[:10]
    inc = pd.read_csv(csv_path)
    res = json.loads((DATA / "resources.json").read_text(encoding="utf-8"))["resources"]
    year = pd.to_datetime(inc.incident_date).dt.year
    years = sorted(year.unique())
    if len(years) < 2:
        raise SystemExit("Need at least two years of incidents (history window + label year).")
    label_year = int(years[-1])
    hist_years = [y for y in years if y < label_year][-2:]

    hist, fut = inc[year.isin(hist_years)], inc[year == label_year]
    X = build_feature_table(hist, res, recent_year=hist_years[-1], city=city)
    lab = label_scores(fut, city)                                        # (8, rows, cols)
    X["label_score"] = lab[X.slot, X.row, X.col]
    X = X[X.insufficient == 0].reset_index(drop=True)              # urban area only
    th = thresholds_from(X["label_score"].to_numpy())
    y = to_level(X["label_score"].to_numpy(), th)
    print("thresholds", th, "class counts", np.bincount(y))

    groups = (X["row"] * 1000 + X["col"]).to_numpy()
    tr, te = next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=7).split(X, y, groups))
    Xtr, Xte, ytr, yte = X.loc[tr, FEATURES], X.loc[te, FEATURES], y[tr], y[te]

    results, cv, fitted = {}, {}, {}

    # --- baseline: past severity-weighted neighbourhood count, same cut-offs -----------------
    base_scores = X["hist_neigh3_slot"].to_numpy() / len(hist_years)
    base_pred = to_level(base_scores, th)[te]
    results["Baseline (history only)"] = scores_for(yte, base_pred)

    # --- cross-validation on training cells --------------------------------------------------
    gkf = GroupKFold(n_splits=3)
    for name in make_models():
        f1s = []
        for ftr, fva in gkf.split(Xtr, ytr, groups[tr]):
            m = fit(name, make_models()[name], Xtr.iloc[ftr], ytr[ftr])
            f1s.append(f1_score(ytr[fva], m.predict_proba(Xtr.iloc[fva]).argmax(1), average="macro"))
        cv[name] = {"macro_f1_mean": float(np.mean(f1s)), "macro_f1_std": float(np.std(f1s)),
                    "folds": [float(v) for v in f1s]}
        print(f"CV {name:20s} macroF1={cv[name]['macro_f1_mean']:.3f} +/- {cv[name]['macro_f1_std']:.3f}")

    # --- final fit on all training cells, evaluate on held-out test cells -------------------
    for name, m in make_models().items():
        fit(name, m, Xtr, ytr)
        proba = m.predict_proba(Xte)
        pred = proba.argmax(1)
        fitted[name] = (m, pred, proba)
        results[name] = scores_for(yte, pred, proba)
        print(f"{name:20s} acc={results[name]['accuracy']:.3f} "
              f"macroF1={results[name]['macro_f1']:.3f} AUC={results[name]['roc_auc_ovr']:.3f}")

    best_name = max(fitted, key=lambda n: results[n]["macro_f1"])
    deployed = max(["Random Forest", "XGBoost"], key=lambda n: results[n]["macro_f1"])
    dmodel, dpred, dproba = fitted[deployed]
    report = classification_report(yte, dpred, target_names=RISK_LEVELS, output_dict=True, zero_division=0)
    cm = confusion_matrix(yte, dpred, labels=[0, 1, 2, 3])

    # Global importance = mean |SHAP| (exact TreeSHAP) on a sample of test rows
    import shap
    sample = Xte.sample(min(300, len(Xte)), random_state=0)
    sv = np.asarray(shap.TreeExplainer(dmodel).shap_values(sample))       # (n, f, k)
    imp = np.abs(sv).mean((0, 2))
    importance = sorted(({"feature": f, "label": FEATURE_LABELS[f], "mean_abs_shap": float(v)}
                         for f, v in zip(FEATURES, imp)), key=lambda d: -d["mean_abs_shap"])
    # Also the model's own impurity / gain importance
    native = getattr(dmodel, "feature_importances_", None)
    native_imp = sorted(({"feature": f, "label": FEATURE_LABELS[f], "importance": float(v)}
                         for f, v in zip(FEATURES, native)), key=lambda d: -d["importance"]) if native is not None else []

    # --- prediction examples from the held-out test cells (2 per actual class) --------------
    examples = []
    te_df = X.loc[te].reset_index(drop=True)
    rng = np.random.default_rng(3)
    for cls in range(4):
        idx = np.where(yte == cls)[0]
        for k in rng.choice(idx, size=min(2, len(idx)), replace=False):
            row = te_df.iloc[k]
            bi, di = split_slot(int(row.slot))
            examples.append({
                "lat": round(float(row.lat), 5), "lon": round(float(row.lon), 5),
                "time_of_day": BUCKETS[bi], "day_type": DAY_TYPES[di],
                "actual": RISK_LEVELS[cls], "predicted": RISK_LEVELS[int(dpred[k])],
                "confidence": round(float(dproba[k].max()), 3),
                "probabilities": {lv: round(float(p), 3) for lv, p in zip(RISK_LEVELS, dproba[k])},
                "past_incidents_800m": round(float(row.hist_neigh3_slot), 1),
            })

    # --- refit deployed model on ALL urban cells ----------------------------------------------
    final = fit(deployed, type(dmodel)(**dmodel.get_params()), X[FEATURES], y)
    trained_at = datetime.now().isoformat(timespec="seconds")
    version = f"{PIPELINE_VERSION}.{datetime.now():%Y%m%d%H%M}-{'rf' if deployed == 'Random Forest' else 'xgb'}-{data_hash[:6]}"
    joblib.dump({"model": final, "model_name": deployed, "features": FEATURES, "levels": RISK_LEVELS,
                 "thresholds": th, "trained_at": trained_at, "model_version": version,
                 "shap_space": "probability" if deployed == "Random Forest" else "log-odds",
                 "history_window_years": len(hist_years), "slots": "time_of_day x day_type",
                 "city": city.key},
                MODELS / "risk_model.joblib")

    data_note = (str(inc["source"].iloc[0]) if "source" in inc else "unknown source")
    metrics = {
        "city": city.name,
        "status": "trained",
        "model_version": version,
        "trained_at": trained_at,
        "training_seconds": round(time.time() - t0, 1),
        "dataset": {
            "incidents_total": int(len(inc)),
            "incidents_history_window": int(len(hist)),
            "incidents_label_period": int(len(fut)),
            "verified_share": round(float((inc.verification_status == "verified").mean()), 3),
            "date_range": [str(inc.incident_date.min()), str(inc.incident_date.max())],
            "categories": int(inc.incident_category.nunique()),
            "resources": len(res),
            "data_sha1": data_hash,
            "rows_total": int(len(X)),
            "n_features": len(FEATURES),
            "features": [{"feature": f, "label": FEATURE_LABELS[f]} for f in FEATURES],
        },
        "setup": {
            "task": "Predict next-period risk level (Low/Moderate/High/Critical) per ~550 m grid cell, "
                    "time of day and day type (weekday/weekend)",
            "features_window": f"{hist_years[0]}-{hist_years[-1]}", "label_period": str(label_year),
            "split": "Spatial hold-out by grid cell (75% train / 25% test cells)",
            "validation": "3-fold spatial GroupKFold cross-validation on training cells",
            "n_train": int(len(tr)), "n_test": int(len(te)),
            "class_counts": {RISK_LEVELS[i]: int(v) for i, v in enumerate(np.bincount(y, minlength=4))},
            "thresholds": th,
            "data_note": f"Incident source: {data_note}. Police/hospital locations are real OpenStreetMap data.",
        },
        "models": results, "cross_validation": cv, "best_by_macro_f1": best_name, "deployed": deployed,
        "deployed_classification_report": report, "deployed_confusion_matrix": cm.tolist(),
        "feature_importance": importance, "native_feature_importance": native_imp,
        "prediction_examples": examples,
    }
    metrics["tracking"] = {"mlflow": log_mlflow(
        results.get(deployed, {}),
        {"city": city.key, "data_hash": data_hash, "label_year": label_year,
         "n_features": len(FEATURES), "n_train": len(tr), "n_test": len(te)},
        deployed, version)}
    (MODELS / "metrics.json").write_text(json.dumps(metrics, indent=1), encoding="utf-8")

    # --- figures + markdown report ------------------------------------------------------------
    fig, ax = plt.subplots(figsize=(4.6, 4))
    ax.imshow(cm, cmap="Purples")
    ax.set_xticks(range(4), RISK_LEVELS)
    ax.set_yticks(range(4), RISK_LEVELS)
    ax.set_xlabel("Predicted")
    ax.set_ylabel(f"Actual ({label_year})")
    for i in range(4):
        for j in range(4):
            ax.text(j, i, cm[i, j], ha="center", va="center",
                    color="white" if cm[i, j] > cm.max() / 2 else "black")
    ax.set_title(f"{deployed} confusion matrix (test cells)")
    fig.tight_layout()
    fig.savefig(REPORTS / "confusion_matrix.png", dpi=150)

    fig, ax = plt.subplots(figsize=(7, 4.4))
    top = importance[:10][::-1]
    ax.barh([d["label"] for d in top], [d["mean_abs_shap"] for d in top], color="#8b5cf6")
    ax.set_xlabel("mean |SHAP value|")
    ax.set_title(f"What drives predicted risk ({deployed}, TreeSHAP)")
    fig.tight_layout()
    fig.savefig(REPORTS / "feature_importance.png", dpi=150)

    names = list(results)
    fig, ax = plt.subplots(figsize=(7, 3.6))
    xs = np.arange(len(names))
    ax.bar(xs - 0.2, [results[n]["accuracy"] for n in names], 0.4, label="Accuracy", color="#c4b5fd")
    ax.bar(xs + 0.2, [results[n]["macro_f1"] for n in names], 0.4, label="Macro F1", color="#7c3aed")
    ax.set_xticks(xs, names, fontsize=8)
    ax.set_ylim(0, 1)
    ax.legend()
    ax.set_title("Model comparison (spatial hold-out)")
    fig.tight_layout()
    fig.savefig(REPORTS / "model_comparison.png", dpi=150)

    lines = ["# AURA-SHIELD - ML Model & Evaluation Report", "",
             f"_Generated {datetime.now():%Y-%m-%d %H:%M} - model version `{version}`_", "",
             "## 1. Task", metrics["setup"]["task"] + ".", "",
             f"- **Dataset:** {len(inc)} incidents ({metrics['dataset']['date_range'][0]} to {metrics['dataset']['date_range'][1]}), "
             f"{len(res)} real police/hospital/fire locations, {len(X)} (cell x slot) rows, {len(FEATURES)} features.",
             f"- **Features** are computed from incidents in **{metrics['setup']['features_window']}**; the **label** is the risk level actually observed in **{label_year}** (temporal prediction, no leakage).",
             "- **Split:** " + metrics["setup"]["split"] + f" -> {len(tr)} training rows, {len(te)} test rows.",
             "- **Validation:** " + metrics["setup"]["validation"] + ".",
             f"- **Class cut-offs** (severity-weighted neighbourhood score, per-week equivalent): Low < {th[0]:.2f} <= Moderate < {th[1]:.2f} <= High < {th[2]:.2f} <= Critical.",
             f"- **Class counts:** {metrics['setup']['class_counts']}", "",
             "> " + metrics["setup"]["data_note"], "",
             "## 2. Model comparison (held-out test cells)", "",
             "| Model | Accuracy | Precision (macro) | Recall (macro) | Macro F1 | Weighted F1 | Quadratic kappa | ROC-AUC (OvR) | CV macro F1 |",
             "|---|---|---|---|---|---|---|---|---|"]
    for n in names:
        r = results[n]
        auc = f"{r['roc_auc_ovr']:.3f}" if r["roc_auc_ovr"] is not None else "-"
        cvs = f"{cv[n]['macro_f1_mean']:.3f} +/- {cv[n]['macro_f1_std']:.3f}" if n in cv else "-"
        lines.append(f"| {n} | {r['accuracy']:.3f} | {r['precision_macro']:.3f} | {r['recall_macro']:.3f} | "
                     f"{r['macro_f1']:.3f} | {r['weighted_f1']:.3f} | {r['kappa_quadratic']:.3f} | {auc} | {cvs} |")
    lines += ["", "### Ranking and calibration diagnostics", "",
              "| Model | PR-AUC (OvR macro) | Brier score | Calibration error |", "|---|---:|---:|---:|"]
    for n in names:
        r = results[n]
        fmt_metric = lambda value: f"{value:.3f}" if value is not None else "-"
        lines.append(f"| {n} | {fmt_metric(r['pr_auc_ovr_macro'])} | {fmt_metric(r['brier_score_macro'])} | {fmt_metric(r['calibration_error'])} |")
    lines += ["", "Calibration error is the 10-bin expected calibration error of the top-class confidence; lower is better.",
              f"Best macro-F1: **{best_name}**. Deployed: **{deployed}** (best SHAP-compatible model; exact TreeSHAP explanations per prediction).", "",
              "![comparison](model_comparison.png)", "",
              "## 3. Deployed model - per-class results", "",
              "| Class | Precision | Recall | F1 | Support |", "|---|---|---|---|---|"]
    for lv in RISK_LEVELS:
        r = report[lv]
        lines.append(f"| {lv} | {r['precision']:.3f} | {r['recall']:.3f} | {r['f1-score']:.3f} | {int(r['support'])} |")
    lines += ["", "![confusion](confusion_matrix.png)", "",
              "## 4. Explainability (XAI)", "",
              "Global importance = mean absolute SHAP contribution over held-out test rows:", ""]
    for d in importance:
        lines.append(f"- {d['label']}: {d['mean_abs_shap']:.3f}")
    lines += ["", "![importance](feature_importance.png)", "",
              "## 5. Prediction examples (held-out test cells)", "",
              "| Location | Slot | Actual | Predicted | Confidence |", "|---|---|---|---|---|"]
    for e in examples:
        lines.append(f"| {e['lat']}, {e['lon']} | {e['time_of_day']} / {e['day_type']} | {e['actual']} | {e['predicted']} | {e['confidence']:.2f} |")
    lines += ["", "## 6. Why these metrics",
              "- **Macro F1** weights every risk class equally, so the rare *High/Critical* classes matter as much as *Low*.",
              "- **Quadratic kappa** rewards predictions that are *close* (Moderate vs High) more than far-off errors (Low vs Critical) - suited to ordered risk levels.",
              "- **ROC-AUC (one-vs-rest)** measures ranking quality independent of the cut-offs.", "",
              "## 7. Limitations",
              "- If the incident source above says SYNTHETIC, the numbers show that the pipeline works, not real-world accuracy. Replace `backend/data/incidents.csv` with a real geo-coded dataset (same columns) and re-run `ml/train.py`.",
              "- Risk is a statistical estimate from past reports - under-reporting and reporting bias carry into the model.",
              "- No environmental indicators (street lighting, footfall) are available in the dataset, so they are not used.",
              "- Cells farther than 16 km from the city centre return *Insufficient data* instead of a prediction."]
    (REPORTS / "model_evaluation.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Saved model {version}, metrics and report in {time.time() - t0:.0f}s.")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--city", default="bengaluru", choices=sorted(CITIES))
    main(ap.parse_args().city)
