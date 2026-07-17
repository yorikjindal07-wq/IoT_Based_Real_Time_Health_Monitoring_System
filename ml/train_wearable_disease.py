"""Train a live-sensor disease-risk model from consented labelled observations.

The current ESP32 supplies heart rate, SpO2, ambient temperature and one ECG
ADC sample. This script intentionally refuses unlabelled data: a prediction
model needs confirmed 0/1 disease outcomes, not invented labels.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline

parser = argparse.ArgumentParser()
parser.add_argument("--data", default="datasets/candidate/wearable_disease_labels.csv")
parser.add_argument("--task", default="wearable_disease_risk")
args = parser.parse_args()

features = ["heart_rate", "spo2", "temperature_c", "ecg"]
frame = pd.read_csv(args.data, comment="#")
missing = [column for column in features + ["disease_label"] if column not in frame]
if missing:
    raise SystemExit(f"Dataset is missing: {', '.join(missing)}")
frame = frame.dropna(subset=["disease_label"])
if len(frame) < 200 or frame["disease_label"].nunique() != 2:
    raise SystemExit("Need at least 200 labelled observations and both 0/1 outcome classes before training.")
X, y = frame[features], frame["disease_label"].astype(int)
train_x, test_x, train_y, test_y = train_test_split(X, y, test_size=.2, stratify=y, random_state=42)
model = Pipeline([("impute", SimpleImputer(strategy="median")),
                  ("classifier", ExtraTreesClassifier(n_estimators=400, class_weight="balanced", min_samples_leaf=4, n_jobs=-1, random_state=42))])
model.fit(train_x, train_y)
probability = model.predict_proba(test_x)[:, 1]
out = Path("ml/artifacts") / args.task; out.mkdir(parents=True, exist_ok=True)
joblib.dump(model, out / "model.joblib")
(out / "metrics.json").write_text(json.dumps({"features": features, "n_train": len(train_x), "n_test": len(test_x), "held_out_auroc": float(roc_auc_score(test_y, probability)), "held_out_pr_auc": float(average_precision_score(test_y, probability)), "research_only": True}, indent=2))
print(f"Saved wearable model to {out}")
