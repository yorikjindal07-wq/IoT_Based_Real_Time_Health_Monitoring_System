"""Train a beat-level ECG baseline with record-wise test separation.

Run after `python ml/acquire_datasets.py --datasets mitbih`.
This is an interpretable baseline, not a clinical arrhythmia detector. It uses
MIT-BIH annotations and keeps entire records out of the training partition.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import wfdb
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, classification_report, f1_score
from sklearn.model_selection import GroupShuffleSplit

parser = argparse.ArgumentParser()
parser.add_argument("--data", default="datasets/raw/mitbih")
parser.add_argument("--max-beats-per-record", type=int, default=2000)
parser.add_argument("--random-state", type=int, default=42)
args = parser.parse_args()

# AAMI-inspired broad beat groups. Other annotation symbols are omitted rather
# than force-labelled, which avoids turning uncertain annotations into labels.
GROUPS = {
    "N": "normal", "L": "normal", "R": "normal", "e": "normal", "j": "normal",
    "A": "supraventricular", "a": "supraventricular", "J": "supraventricular", "S": "supraventricular",
    "V": "ventricular", "E": "ventricular", "F": "fusion", "/": "unknown",
}

root = Path(args.data)
record_lists = list(root.rglob("RECORDS"))
if not record_lists:
    raise SystemExit("MIT-BIH RECORDS file not found. Run: python ml/acquire_datasets.py --datasets mitbih")
record_dir = record_lists[0].parent
records = [line.strip() for line in record_lists[0].read_text().splitlines() if line.strip()]
beats, labels, groups = [], [], []
left, right = 90, 110
for record_name in records:
    record = wfdb.rdrecord(str(record_dir / record_name), channels=[0])
    annotation = wfdb.rdann(str(record_dir / record_name), "atr")
    signal = record.p_signal[:, 0]
    taken = 0
    for location, symbol in zip(annotation.sample, annotation.symbol):
        label = GROUPS.get(symbol)
        if label is None or location - left < 0 or location + right >= len(signal):
            continue
        beat = signal[location - left:location + right].astype("float32")
        scale = beat.std()
        if scale == 0:
            continue
        beats.append((beat - beat.mean()) / scale)
        labels.append(label)
        groups.append(record_name)
        taken += 1
        if taken >= args.max_beats_per_record:
            break

X, y, group_ids = np.asarray(beats), np.asarray(labels), np.asarray(groups)
if len(np.unique(group_ids)) < 5:
    raise RuntimeError("Too few ECG records were loaded for a record-wise evaluation.")
splitter = GroupShuffleSplit(n_splits=1, test_size=.20, random_state=args.random_state)
train_idx, test_idx = next(splitter.split(X, y, groups=group_ids))
model = ExtraTreesClassifier(n_estimators=350, class_weight="balanced", min_samples_leaf=2, n_jobs=-1, random_state=args.random_state)
model.fit(X[train_idx], y[train_idx])
prediction = model.predict(X[test_idx])
metrics = {
    "n_beats": int(len(X)), "n_train_beats": int(len(train_idx)), "n_test_beats": int(len(test_idx)),
    "train_records": sorted(set(group_ids[train_idx])), "test_records": sorted(set(group_ids[test_idx])),
    "accuracy": accuracy_score(y[test_idx], prediction), "balanced_accuracy": balanced_accuracy_score(y[test_idx], prediction),
    "macro_f1": f1_score(y[test_idx], prediction, average="macro"),
    "classification_report": classification_report(y[test_idx], prediction, output_dict=True, zero_division=0),
}
out = Path("ml/artifacts/arrhythmia_mitbih")
out.mkdir(parents=True, exist_ok=True)
joblib.dump({"model": model, "classes": model.classes_, "left": left, "right": right}, out / "model.joblib")
(out / "metrics.json").write_text(json.dumps(metrics, indent=2))
print(json.dumps({key: value for key, value in metrics.items() if key not in {"classification_report", "train_records", "test_records"}}, indent=2))
