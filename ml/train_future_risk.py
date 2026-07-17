"""Train calibrated fixed-horizon future-disease risk models from longitudinal data.

This script deliberately refuses cross-sectional or prevalent-disease data. The
input must contain one baseline row per patient, follow-up time, a future event
label, and an indicator showing the disease was absent at baseline.

Example:
  python ml/train_future_risk.py --task heart_10y --data datasets/approved/framingham_chd.csv \
    --event-column chd_event --followup-column followup_years --baseline-column baseline_chd
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV, calibration_curve
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

ROOT = Path(__file__).resolve().parents[1]
FEATURES = [
    "age", "sex", "bmi", "systolic_bp", "diastolic_bp", "glucose_mg_dl", "hba1c_pct",
    "total_cholesterol", "hdl_cholesterol", "smoking_status", "bp_treatment",
    "diabetes_family_history", "waist_cm", "activity_minutes_week",
]

parser = argparse.ArgumentParser()
parser.add_argument("--task", required=True, choices=("heart_10y", "diabetes_3y", "diabetes_5y", "stroke_5y", "stroke_10y"))
parser.add_argument("--data", required=True)
parser.add_argument("--event-column", required=True)
parser.add_argument("--followup-column", required=True)
parser.add_argument("--baseline-column", required=True, help="1 means the disease was present at baseline and must be excluded")
parser.add_argument("--features", default="", help="Optional comma-separated baseline features. Defaults to usable documented columns in the file.")
parser.add_argument("--random-state", type=int, default=42)
args = parser.parse_args()

horizon = int(args.task.rsplit("_", 1)[1][:-1])
frame = pd.read_csv(args.data)
selected_features = [name.strip() for name in args.features.split(",") if name.strip()] if args.features else [name for name in FEATURES if name in frame.columns]
if len(selected_features) < 5:
    raise SystemExit("At least five documented baseline features are required. Pass --features explicitly if needed.")
required = set(selected_features + [args.event_column, args.followup_column, args.baseline_column])
missing = sorted(required - set(frame.columns))
if missing:
    raise SystemExit(f"Dataset is not suitable for future-risk training; missing columns: {', '.join(missing)}")

# A participant who already has the disease is not eligible for incident-risk prediction.
eligible = frame[(frame[args.baseline_column] == 0) & (frame[args.followup_column] >= horizon)].copy()
eligible["target"] = eligible[args.event_column].astype(int)
if eligible.target.nunique() != 2:
    raise SystemExit("Eligible cohort needs both future-event and no-event participants.")
if len(eligible) < 1000:
    raise SystemExit("Refusing to train on fewer than 1,000 eligible participants; obtain a larger longitudinal cohort.")

X, y = eligible[selected_features], eligible.target
train_x, test_x, train_y, test_y = train_test_split(X, y, test_size=.2, stratify=y, random_state=args.random_state)
numeric = [name for name in selected_features if name not in {"sex", "smoking_status", "bp_treatment", "diabetes_family_history"}]
categorical = [name for name in selected_features if name not in numeric]
preprocess = ColumnTransformer([
    ("numeric", Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), numeric),
    ("categorical", Pipeline([("impute", SimpleImputer(strategy="most_frequent")), ("onehot", OneHotEncoder(handle_unknown="ignore"))]), categorical),
])

# Calibrated probability is essential for risk communication. ExtraTrees models
# nonlinear relationships; calibration is fitted only within the training split.
base = ExtraTreesClassifier(n_estimators=600, min_samples_leaf=8, class_weight="balanced", n_jobs=-1, random_state=args.random_state)
pipeline = Pipeline([("preprocess", preprocess), ("classifier", base)])
model = CalibratedClassifierCV(pipeline, method="isotonic", cv=5)
model.fit(train_x, train_y)
probability = model.predict_proba(test_x)[:, 1]
observed, predicted = calibration_curve(test_y, probability, n_bins=10, strategy="quantile")

out = ROOT / "ml" / "artifacts" / "future_risk" / args.task
out.mkdir(parents=True, exist_ok=True)
joblib.dump(model, out / "model.joblib")
(out / "schema.json").write_text(json.dumps({"features": selected_features, "horizon_years": horizon, "task": args.task}, indent=2))
metrics = {
    "task": args.task, "dataset": str(args.data), "eligible_participants": len(eligible), "event_prevalence": float(y.mean()),
    "held_out_auroc": float(roc_auc_score(test_y, probability)), "held_out_pr_auc": float(average_precision_score(test_y, probability)),
    "held_out_brier_score": float(brier_score_loss(test_y, probability)),
    "calibration": [{"predicted": float(p), "observed": float(o)} for p, o in zip(predicted, observed)],
    "warning": "Internal held-out evaluation only. External validation is required before clinical use.",
}
(out / "metrics.json").write_text(json.dumps(metrics, indent=2))
print(json.dumps(metrics, indent=2))
