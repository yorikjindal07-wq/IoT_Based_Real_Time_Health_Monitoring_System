"""Train research-only baselines from the locally supplied Kaggle/UCI CSV files.

These models are deliberately stored under ``ml/artifacts/supplied_*`` because
their input columns differ from the dashboard screening form.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

parser = argparse.ArgumentParser()
parser.add_argument("--downloads", required=True, type=Path)
parser.add_argument("--random-state", type=int, default=42)
args = parser.parse_args()

sources = {
    "supplied_heart": ("heart.csv", "target"),
    "supplied_diabetes": ("diabetes.csv", "Outcome"),
    "supplied_stroke": ("healthcare-dataset-stroke-data.csv", "stroke"),
}

for name, (filename, target) in sources.items():
    path = args.downloads / filename
    frame = pd.read_csv(path).dropna(subset=[target])
    if name == "supplied_stroke":
        frame = frame.drop(columns=["id"])
    y = frame.pop(target).astype(int)
    X_train, X_test, y_train, y_test = train_test_split(
        frame, y, test_size=.2, stratify=y, random_state=args.random_state
    )
    numeric = X_train.select_dtypes(include="number").columns.tolist()
    categorical = [column for column in X_train if column not in numeric]
    preprocess = ColumnTransformer([
        ("numeric", SimpleImputer(strategy="median"), numeric),
        ("categorical", Pipeline([("impute", SimpleImputer(strategy="most_frequent")),
                                   ("onehot", OneHotEncoder(handle_unknown="ignore"))]), categorical),
    ])
    model = Pipeline([("preprocess", preprocess),
                      ("classifier", ExtraTreesClassifier(n_estimators=400, class_weight="balanced",
                                                           min_samples_leaf=3, n_jobs=-1,
                                                           random_state=args.random_state))])
    model.fit(X_train, y_train)
    probability = model.predict_proba(X_test)[:, 1]
    metrics = {"source_file": str(path), "target": target, "n_train": len(X_train), "n_test": len(X_test),
               "prevalence": float(y.mean()), "held_out_auroc": float(roc_auc_score(y_test, probability)),
               "held_out_pr_auc": float(average_precision_score(y_test, probability)),
               "research_only": True,
               "note": "Feature schema differs from the live dashboard; this artifact is not served by the API."}
    out = Path("ml/artifacts") / name
    out.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, out / "model.joblib")
    (out / "metrics.json").write_text(json.dumps(metrics, indent=2))
    print(name, json.dumps(metrics))
