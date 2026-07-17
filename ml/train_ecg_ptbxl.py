"""Train a patient-disjoint PTB-XL ECG baseline using the official folds.

This deliberately uses compact waveform features so it runs on an ordinary PC.
It predicts whether an ECG has a non-normal rhythm annotation. For a 1-D CNN,
use this exact patient split and benchmark it against this baseline; do not mix
segments from one patient across train and test folds.
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import wfdb
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.metrics import accuracy_score, average_precision_score, f1_score, precision_score, recall_score, roc_auc_score

parser = argparse.ArgumentParser()
parser.add_argument("--data", default="datasets/raw/ptbxl")
parser.add_argument("--random-state", type=int, default=42)
args = parser.parse_args()

root = Path(args.data)
metadata_paths = list(root.rglob("ptbxl_database.csv"))
statement_paths = list(root.rglob("scp_statements.csv"))
if not metadata_paths or not statement_paths:
    raise SystemExit("PTB-XL files not found. Run: python ml/acquire_datasets.py --datasets ptbxl")
base = metadata_paths[0].parent
metadata = pd.read_csv(metadata_paths[0], index_col="ecg_id")
statements = pd.read_csv(statement_paths[0], index_col=0)
rhythm_codes = set(statements.index[statements["rhythm"] == 1])


def rhythm_target(codes_text: str):
    codes = set(ast.literal_eval(codes_text))
    if "NORM" in codes:
        return 0
    if codes & rhythm_codes:
        return 1
    return None


metadata["target"] = metadata["scp_codes"].map(rhythm_target)
metadata = metadata.dropna(subset=["target"])


def waveform_features(record_path: Path) -> np.ndarray:
    signal, _ = wfdb.rdsamp(str(record_path))
    # Aggregate each of the 12 leads: no random segments and no test-fold leakage.
    return np.concatenate([
        signal.mean(axis=0), signal.std(axis=0), signal.min(axis=0), signal.max(axis=0),
        np.quantile(signal, .25, axis=0), np.quantile(signal, .75, axis=0), np.mean(signal ** 2, axis=0),
    ]).astype("float32")


features, labels, folds = [], [], []
for ecg_id, row in metadata.iterrows():
    try:
        features.append(waveform_features(base / row["filename_lr"]))
        labels.append(int(row["target"])); folds.append(int(row["strat_fold"]))
    except (FileNotFoundError, ValueError):
        continue
X, y, folds = np.asarray(features), np.asarray(labels), np.asarray(folds)
train = folds <= 8
test = folds == 10
if not train.any() or not test.any():
    raise RuntimeError("PTB-XL official folds were not loaded as expected.")
model = ExtraTreesClassifier(n_estimators=450, class_weight="balanced", min_samples_leaf=3, n_jobs=-1, random_state=args.random_state)
model.fit(X[train], y[train]); probability = model.predict_proba(X[test])[:, 1]; prediction = (probability >= .5).astype(int)
metrics = {
    "n_total": int(len(y)), "n_train": int(train.sum()), "n_test": int(test.sum()), "test_prevalence": float(y[test].mean()),
    "accuracy": accuracy_score(y[test], prediction), "precision": precision_score(y[test], prediction, zero_division=0),
    "recall": recall_score(y[test], prediction, zero_division=0), "f1": f1_score(y[test], prediction, zero_division=0),
    "auroc": roc_auc_score(y[test], probability), "pr_auc": average_precision_score(y[test], probability),
    "target": "non-normal PTB-XL rhythm annotation",
}
out = Path("ml/artifacts/arrhythmia_ptbxl"); out.mkdir(parents=True, exist_ok=True)
joblib.dump({"model": model, "feature": "per-lead distributional waveform features"}, out / "model.joblib")
(out / "metrics.json").write_text(json.dumps(metrics, indent=2))
print(json.dumps(metrics, indent=2))
