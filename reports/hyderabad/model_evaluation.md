# AURA-SHIELD - ML Model & Evaluation Report

_Generated 2026-12-02 11:44 - model version `2.0.202612021144-rf-1f2d69`_

## 1. Task
Predict next-period risk level (Low/Moderate/High/Critical) per ~550 m grid cell, time of day and day type (weekday/weekend).

- **Dataset:** 8277 incidents (2023-01-01 to 2025-12-30), 1646 real police/hospital/fire locations, 36912 (cell x slot) rows, 17 features.
- **Features** are computed from incidents in **2023-2024**; the **label** is the risk level actually observed in **2025** (temporal prediction, no leakage).
- **Split:** Spatial hold-out by grid cell (75% train / 25% test cells) -> 27680 training rows, 9232 test rows.
- **Validation:** 3-fold spatial GroupKFold cross-validation on training cells.
- **Class cut-offs** (severity-weighted neighbourhood score, per-week equivalent): Low < 2.33 <= Moderate < 7.70 <= High < 17.99 <= Critical.
- **Class counts:** {'Low': 31390, 'Moderate': 3721, 'High': 1354, 'Critical': 447}

> Incident source: SYNTHETIC (calibrated to NCRB city-level scale). Police/hospital locations are real OpenStreetMap data.

## 2. Model comparison (held-out test cells)

| Model | Accuracy | Precision (macro) | Recall (macro) | Macro F1 | Weighted F1 | Quadratic kappa | ROC-AUC (OvR) | CV macro F1 |
|---|---|---|---|---|---|---|---|---|
| Baseline (history only) | 0.866 | 0.648 | 0.569 | 0.603 | 0.862 | 0.736 | - | - |
| Random Forest | 0.889 | 0.665 | 0.660 | 0.662 | 0.887 | 0.815 | 0.954 | 0.671 +/- 0.007 |
| Gradient Boosting | 0.790 | 0.590 | 0.708 | 0.629 | 0.821 | 0.704 | 0.929 | 0.629 +/- 0.010 |
| XGBoost | 0.813 | 0.613 | 0.705 | 0.643 | 0.838 | 0.725 | 0.939 | 0.655 +/- 0.008 |

Best macro-F1: **Random Forest**. Deployed: **Random Forest** (best SHAP-compatible model; exact TreeSHAP explanations per prediction).

![comparison](model_comparison.png)

## 3. Deployed model - per-class results

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| Low | 0.950 | 0.960 | 0.955 | 7809 |
| Moderate | 0.520 | 0.462 | 0.489 | 949 |
| High | 0.521 | 0.567 | 0.543 | 353 |
| Critical | 0.669 | 0.653 | 0.661 | 121 |

![confusion](confusion_matrix.png)

## 4. Explainability (XAI)

Global importance = mean absolute SHAP contribution over held-out test rows:

- Incident density within ~1.4 km: 0.103
- Past incidents within ~800 m at this time and day type: 0.064
- Past incidents in this exact area (all times): 0.043
- Distance from city centre: 0.022
- Time of day: 0.021
- Distance to nearest police station: 0.018
- Weekend: 0.014
- Share of nearby incidents happening on weekends: 0.014
- Hospitals within 1 km: 0.012
- Past incidents in this exact area at this time and day type: 0.010
- Average severity of nearby incidents: 0.010
- Distance to nearest hospital: 0.008
- Share of nearby incidents that were violent / contact offences: 0.008
- Share of nearby incidents happening at night: 0.008
- Night-time (22:00-06:00): 0.008
- Recent trend of nearby incidents (rising/falling): 0.005
- Police stations within 1 km: 0.001

![importance](feature_importance.png)

## 5. Prediction examples (held-out test cells)

| Location | Slot | Actual | Predicted | Confidence |
|---|---|---|---|---|
| 17.4575, 78.5325 | morning / weekday | Low | Low | 0.91 |
| 17.3725, 78.3325 | evening / weekend | Low | Low | 0.54 |
| 17.4025, 78.4575 | evening / weekday | Moderate | High | 0.56 |
| 17.4775, 78.3575 | afternoon / weekday | Moderate | Moderate | 0.62 |
| 17.4075, 78.4375 | afternoon / weekend | High | Moderate | 0.50 |
| 17.4075, 78.4725 | night / weekend | High | High | 0.53 |
| 17.4575, 78.3875 | night / weekday | Critical | High | 0.66 |
| 17.4275, 78.5025 | evening / weekday | Critical | Critical | 0.88 |

## 6. Why these metrics
- **Macro F1** weights every risk class equally, so the rare *High/Critical* classes matter as much as *Low*.
- **Quadratic kappa** rewards predictions that are *close* (Moderate vs High) more than far-off errors (Low vs Critical) - suited to ordered risk levels.
- **ROC-AUC (one-vs-rest)** measures ranking quality independent of the cut-offs.

## 7. Limitations
- If the incident source above says SYNTHETIC, the numbers show that the pipeline works, not real-world accuracy. Replace `backend/data/incidents.csv` with a real geo-coded dataset (same columns) and re-run `ml/train.py`.
- Risk is a statistical estimate from past reports - under-reporting and reporting bias carry into the model.
- No environmental indicators (street lighting, footfall) are available in the dataset, so they are not used.
- Cells farther than 16 km from the city centre return *Insufficient data* instead of a prediction.