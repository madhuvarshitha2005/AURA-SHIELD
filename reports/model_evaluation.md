# AURA-SHIELD - ML Model & Evaluation Report

_Generated 2026-12-07 10:02 - model version `2.0.202612071002-rf-147957`_

## 1. Task
Predict next-period risk level (Low/Moderate/High/Critical) per ~550 m grid cell, time of day and day type (weekday/weekend).

- **Dataset:** 12416 incidents (2023-01-01 to 2025-12-30), 1263 real police/hospital/fire locations, 21272 (cell x slot) rows, 17 features.
- **Features** are computed from incidents in **2023-2024**; the **label** is the risk level actually observed in **2025** (temporal prediction, no leakage).
- **Split:** Spatial hold-out by grid cell (75% train / 25% test cells) -> 15952 training rows, 5320 test rows.
- **Validation:** 3-fold spatial GroupKFold cross-validation on training cells.
- **Class cut-offs** (severity-weighted neighbourhood score, per-week equivalent): Low < 2.80 <= Moderate < 8.63 <= High < 23.33 <= Critical.
- **Class counts:** {'Low': 15629, 'Moderate': 3651, 'High': 1492, 'Critical': 500}

> Incident source: SYNTHETIC (calibrated to NCRB city-level scale). Police/hospital locations are real OpenStreetMap data.

## 2. Model comparison (held-out test cells)

| Model | Accuracy | Precision (macro) | Recall (macro) | Macro F1 | Weighted F1 | Quadratic kappa | ROC-AUC (OvR) | CV macro F1 |
|---|---|---|---|---|---|---|---|---|
| Baseline (history only) | 0.769 | 0.649 | 0.617 | 0.631 | 0.766 | 0.745 | - | - |
| Random Forest | 0.812 | 0.701 | 0.683 | 0.691 | 0.807 | 0.806 | 0.928 | 0.667 +/- 0.009 |
| Gradient Boosting | 0.736 | 0.645 | 0.718 | 0.670 | 0.758 | 0.748 | 0.907 | 0.645 +/- 0.006 |
| XGBoost | 0.751 | 0.659 | 0.713 | 0.677 | 0.770 | 0.758 | 0.915 | 0.664 +/- 0.013 |

### Ranking and calibration diagnostics

| Model | PR-AUC (OvR macro) | Brier score | Calibration error |
|---|---:|---:|---:|
| Baseline (history only) | - | - | - |
| Random Forest | 0.732 | 0.066 | 0.052 |
| Gradient Boosting | 0.687 | 0.087 | 0.031 |
| XGBoost | 0.710 | 0.082 | 0.018 |

Calibration error is the 10-bin expected calibration error of the top-class confidence; lower is better.
Best macro-F1: **Random Forest**. Deployed: **Random Forest** (best SHAP-compatible model; exact TreeSHAP explanations per prediction).

![comparison](model_comparison.png)

## 3. Deployed model - per-class results

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| Low | 0.891 | 0.921 | 0.906 | 3887 |
| Moderate | 0.509 | 0.441 | 0.473 | 922 |
| High | 0.630 | 0.621 | 0.626 | 375 |
| Critical | 0.773 | 0.750 | 0.761 | 136 |

![confusion](confusion_matrix.png)

## 4. Explainability (XAI)

Global importance = mean absolute SHAP contribution over held-out test rows:

- Incident density within ~1.4 km: 0.090
- Past incidents within ~800 m at this time and day type: 0.082
- Past incidents in this exact area (all times): 0.041
- Time of day: 0.024
- Past incidents in this exact area at this time and day type: 0.015
- Hospitals within 1 km: 0.012
- Night-time (22:00-06:00): 0.010
- Distance from city centre: 0.010
- Distance to nearest police station: 0.010
- Share of nearby incidents happening on weekends: 0.009
- Share of nearby incidents that were violent / contact offences: 0.009
- Share of nearby incidents happening at night: 0.008
- Weekend: 0.008
- Distance to nearest hospital: 0.007
- Average severity of nearby incidents: 0.007
- Recent trend of nearby incidents (rising/falling): 0.006
- Police stations within 1 km: 0.001

![importance](feature_importance.png)

## 5. Prediction examples (held-out test cells)

| Location | Slot | Actual | Predicted | Confidence |
|---|---|---|---|---|
| 12.9975, 77.7125 | morning / weekday | Low | Low | 0.77 |
| 12.9175, 77.6525 | evening / weekend | Low | Low | 0.75 |
| 12.9125, 77.5375 | evening / weekday | Moderate | Moderate | 0.56 |
| 13.0225, 77.5275 | afternoon / weekday | Moderate | Moderate | 0.48 |
| 12.8475, 77.6525 | afternoon / weekend | High | Moderate | 0.50 |
| 12.9625, 77.6325 | night / weekend | High | High | 0.69 |
| 12.9675, 77.6375 | night / weekday | Critical | Critical | 0.86 |
| 12.9375, 77.6225 | evening / weekday | Critical | Critical | 0.71 |

## 6. Why these metrics
- **Macro F1** weights every risk class equally, so the rare *High/Critical* classes matter as much as *Low*.
- **Quadratic kappa** rewards predictions that are *close* (Moderate vs High) more than far-off errors (Low vs Critical) - suited to ordered risk levels.
- **ROC-AUC (one-vs-rest)** measures ranking quality independent of the cut-offs.

## 7. Limitations
- If the incident source above says SYNTHETIC, the numbers show that the pipeline works, not real-world accuracy. Replace `backend/data/incidents.csv` with a real geo-coded dataset (same columns) and re-run `ml/train.py`.
- Risk is a statistical estimate from past reports - under-reporting and reporting bias carry into the model.
- No environmental indicators (street lighting, footfall) are available in the dataset, so they are not used.
- Cells farther than 16 km from the city centre return *Insufficient data* instead of a prediction.