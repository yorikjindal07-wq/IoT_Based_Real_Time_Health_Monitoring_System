"""Train a subject-wise fall classifier from an unpacked SisFall dataset.

Download SisFall from its official provider, unpack it to datasets/raw/sisfall,
then run this script. It never splits windows from the same subject across train
and test data, avoiding the common and misleading random-window evaluation.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import joblib
import numpy as np
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, classification_report, f1_score
from sklearn.model_selection import GroupShuffleSplit

parser = argparse.ArgumentParser()
parser.add_argument("--data", default="datasets/raw/sisfall")
parser.add_argument("--window-samples", type=int, default=400)
parser.add_argument("--stride-samples", type=int, default=200)
parser.add_argument("--max-windows-per-file", type=int, default=30)
parser.add_argument("--random-state", type=int, default=42)
args = parser.parse_args()


def parse_signal(path: Path) -> np.ndarray:
    rows = []
    for line in path.read_text(errors="ignore").splitlines():
        values = line.strip().rstrip(";").split(",")
        if len(values) < 6:
            continue
        try:
            rows.append([float(value.strip()) for value in values[:6]])
        except ValueError:
            continue
    return np.asarray(rows, dtype="float32")


def window_features(window: np.ndarray) -> np.ndarray:
    acceleration = window[:, :3]
    gyroscope = window[:, 3:6]
    magnitude = np.linalg.norm(acceleration, axis=1)
    features = []
    for matrix in (acceleration, gyroscope):
        features.extend(matrix.mean(axis=0)); features.extend(matrix.std(axis=0))
        features.extend(matrix.min(axis=0)); features.extend(matrix.max(axis=0))
        features.extend(np.mean(matrix ** 2, axis=0))
    features.extend([magnitude.mean(), magnitude.std(), magnitude.min(), magnitude.max(), np.mean(magnitude ** 2)])
    return np.asarray(features, dtype="float32")


root = Path(args.data)
files = list(root.rglob("*.txt"))
if not files:
    raise SystemExit("No SisFall .txt files found. Unpack the official dataset into datasets/raw/sisfall first.")
X, y, subjects = [], [], []
for path in files:
    # Files beginning with F are falls; D files are activities of daily living.
    activity = path.name.upper().startswith("F")
    if not (activity or path.name.upper().startswith("D")):
        continue
    match = re.search(r"S[AE]\d+", path.name.upper())
    if not match:
        continue
    values = parse_signal(path)
    count = 0
    for start in range(0, max(0, len(values) - args.window_samples + 1), args.stride_samples):
        X.append(window_features(values[start:start + args.window_samples]))
        y.append(int(activity)); subjects.append(match.group(0)); count += 1
        if count >= args.max_windows_per_file:
            break
X, y, subjects = np.asarray(X), np.asarray(y), np.asarray(subjects)
if len(np.unique(subjects)) < 5:
    raise RuntimeError("Too few subjects parsed. Verify the SisFall folder layout and filenames.")
splitter = GroupShuffleSplit(n_splits=1, test_size=.20, random_state=args.random_state)
train_idx, test_idx = next(splitter.split(X, y, groups=subjects))
model = ExtraTreesClassifier(n_estimators=400, class_weight="balanced", min_samples_leaf=2, n_jobs=-1, random_state=args.random_state)
model.fit(X[train_idx], y[train_idx]); prediction = model.predict(X[test_idx])
metrics = {
    "n_windows": int(len(X)), "n_subjects": int(len(np.unique(subjects))),
    "accuracy": accuracy_score(y[test_idx], prediction), "balanced_accuracy": balanced_accuracy_score(y[test_idx], prediction),
    "macro_f1": f1_score(y[test_idx], prediction, average="macro"),
    "classification_report": classification_report(y[test_idx], prediction, target_names=["activity", "fall"], output_dict=True, zero_division=0),
}
out = Path("ml/artifacts/fall_sisfall"); out.mkdir(parents=True, exist_ok=True)
joblib.dump({"model": model, "window_samples": args.window_samples}, out / "model.joblib")
(out / "metrics.json").write_text(json.dumps(metrics, indent=2))
print(json.dumps({key: value for key, value in metrics.items() if key != "classification_report"}, indent=2))
