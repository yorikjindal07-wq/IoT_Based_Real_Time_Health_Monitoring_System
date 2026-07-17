"""Train a subject-disjoint stress/activity classifier from PhysioNet data.

Only BVP, acceleration and temperature are used, because those are the signals
closest to the current VitalWatch hardware. EDA is intentionally excluded.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, classification_report, f1_score
from sklearn.model_selection import GroupShuffleSplit

parser = argparse.ArgumentParser()
parser.add_argument("--data", default="datasets/raw/wearable_stress")
parser.add_argument("--window-seconds", type=int, default=60)
parser.add_argument("--random-state", type=int, default=42)
args = parser.parse_args()


def read_empatica(path: Path) -> np.ndarray:
    return pd.read_csv(path, skiprows=2, header=None).apply(pd.to_numeric, errors="coerce").dropna().to_numpy(dtype="float32")


def summary(values: np.ndarray) -> list[float]:
    return [float(values.mean()), float(values.std()), float(values.min()), float(values.max()), float(np.mean(values ** 2)), float(np.quantile(values, .25)), float(np.quantile(values, .75))]


root = Path(args.data)
parents = list(root.rglob("Wearable_Dataset"))
if not parents:
    raise SystemExit("Wearable Dataset folder not found. Run: python ml/acquire_datasets.py --datasets wearable_stress")
data_root = parents[0]
classes = {"STRESS": "stress", "AEROBIC": "aerobic", "ANAEROBIC": "anaerobic"}
X, y, subjects = [], [], []
for folder_name, label in classes.items():
    category = data_root / folder_name
    if not category.exists():
        continue
    for subject_dir in (path for path in category.iterdir() if path.is_dir()):
        try:
            bvp = read_empatica(subject_dir / "BVP.csv")[:, 0]
            acc = read_empatica(subject_dir / "ACC.csv")[:, :3]
            temp = read_empatica(subject_dir / "TEMP.csv")[:, 0]
        except (FileNotFoundError, ValueError, pd.errors.EmptyDataError):
            continue
        windows = min(len(bvp) // (64 * args.window_seconds), len(acc) // (32 * args.window_seconds), len(temp) // (4 * args.window_seconds))
        for index in range(windows):
            bvp_window = bvp[index * 64 * args.window_seconds:(index + 1) * 64 * args.window_seconds]
            acc_window = acc[index * 32 * args.window_seconds:(index + 1) * 32 * args.window_seconds]
            temp_window = temp[index * 4 * args.window_seconds:(index + 1) * 4 * args.window_seconds]
            values = summary(bvp_window) + summary(np.linalg.norm(acc_window, axis=1)) + summary(temp_window)
            X.append(values); y.append(label); subjects.append(subject_dir.name)
X, y, subjects = np.asarray(X), np.asarray(y), np.asarray(subjects)
if len(np.unique(subjects)) < 5:
    raise RuntimeError("Too few subjects parsed for subject-wise evaluation.")
splitter = GroupShuffleSplit(n_splits=1, test_size=.20, random_state=args.random_state)
train_idx, test_idx = next(splitter.split(X, y, groups=subjects))
model = ExtraTreesClassifier(n_estimators=400, class_weight="balanced", min_samples_leaf=2, n_jobs=-1, random_state=args.random_state)
model.fit(X[train_idx], y[train_idx]); prediction = model.predict(X[test_idx])
metrics = {"n_windows": int(len(X)), "n_subjects": int(len(np.unique(subjects))),
           "accuracy": accuracy_score(y[test_idx], prediction), "balanced_accuracy": balanced_accuracy_score(y[test_idx], prediction),
           "macro_f1": f1_score(y[test_idx], prediction, average="macro"),
           "classification_report": classification_report(y[test_idx], prediction, output_dict=True, zero_division=0),
           "features": ["BVP", "accelerometer magnitude", "temperature"], "excluded_feature": "EDA"}
out = Path("ml/artifacts/stress_activity"); out.mkdir(parents=True, exist_ok=True)
joblib.dump({"model": model, "window_seconds": args.window_seconds}, out / "model.joblib")
(out / "metrics.json").write_text(json.dumps(metrics, indent=2))
print(json.dumps({key: value for key, value in metrics.items() if key != "classification_report"}, indent=2))
