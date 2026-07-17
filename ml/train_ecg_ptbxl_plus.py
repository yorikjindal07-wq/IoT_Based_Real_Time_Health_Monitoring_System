"""Train a patient-disjoint PTB-XL rhythm baseline with PTB-XL+ ECG features.

PTB-XL+ supplements the existing PTB-XL ECG records; it does not add new
patients. It is used here to compare richer ECG features against the compact
waveform-statistics baseline in train_ecg_ptbxl.py.
"""
from __future__ import annotations

import argparse
import ast
import json
from pathlib import Path

import joblib
import pandas as pd
from sklearn.ensemble import ExtraTreesClassifier
from sklearn.impute import SimpleImputer
from sklearn.metrics import accuracy_score, average_precision_score, f1_score, precision_score, recall_score, roc_auc_score
from sklearn.pipeline import Pipeline

parser = argparse.ArgumentParser()
parser.add_argument("--ptbxl", default="datasets/raw/ptbxl")
parser.add_argument("--ptbxl-plus", default="datasets/raw/ptbxl_plus")
parser.add_argument("--random-state", type=int, default=42)
args = parser.parse_args()


def one_file(root: Path, name: str) -> Path:
    paths = list(root.rglob(name))
    if not paths:
        raise SystemExit(f"{name} not found. Download PTB-XL and PTB-XL+ first.")
    return paths[0]


metadata_path = one_file(Path(args.ptbxl), "ptbxl_database.csv")
statements_path = one_file(Path(args.ptbxl), "scp_statements.csv")
features_path = one_file(Path(args.ptbxl_plus), "12sl_features.csv")
metadata = pd.read_csv(metadata_path, index_col="ecg_id")
statements = pd.read_csv(statements_path, index_col=0)
rhythm_codes = set(statements.index[statements["rhythm"] == 1])


def rhythm_target(codes_text: str) -> int | None:
    codes = set(ast.literal_eval(codes_text))
    if "NORM" in codes:
        return 0
    return 1 if codes & rhythm_codes else None


metadata["target"] = metadata["scp_codes"].map(rhythm_target)
metadata = metadata.dropna(subset=["target"])
features = pd.read_csv(features_path)
if "ecg_id" not in features:
    raise RuntimeError("PTB-XL+ 12SL feature file has no ecg_id column.")
features = features.set_index("ecg_id").apply(pd.to_numeric, errors="coerce")
joined = metadata[["target", "strat_fold"]].join(features, how="inner").drop(columns=[], errors="ignore")
X = joined.drop(columns=["target", "strat_fold"])
y = joined["target"].astype(int)
folds = joined["strat_fold"].astype(int)
train, test = folds <= 8, folds == 10
if not train.any() or not test.any():
    raise RuntimeError("PTB-XL official folds were not loaded as expected.")

model = Pipeline([
    ("impute", SimpleImputer(strategy="median")),
    ("classifier", ExtraTreesClassifier(n_estimators=700, class_weight="balanced", min_samples_leaf=2,
                                          max_features="sqrt", n_jobs=-1, random_state=args.random_state)),
])
model.fit(X.loc[train], y.loc[train])
probability = model.predict_proba(X.loc[test])[:, 1]
prediction = (probability >= .5).astype(int)
metrics = {
    "n_total": int(len(joined)), "n_train": int(train.sum()), "n_test": int(test.sum()),
    "n_features": int(X.shape[1]), "test_prevalence": float(y.loc[test].mean()),
    "accuracy": accuracy_score(y.loc[test], prediction), "precision": precision_score(y.loc[test], prediction, zero_division=0),
    "recall": recall_score(y.loc[test], prediction, zero_division=0), "f1": f1_score(y.loc[test], prediction, zero_division=0),
    "auroc": roc_auc_score(y.loc[test], probability), "pr_auc": average_precision_score(y.loc[test], probability),
    "target": "non-normal PTB-XL rhythm annotation", "split": "official PTB-XL strat_fold",
}
out = Path("ml/artifacts/arrhythmia_ptbxl_plus")
out.mkdir(parents=True, exist_ok=True)
joblib.dump({"model": model, "feature_source": "PTB-XL+ 12SL ECG features", "columns": X.columns.tolist()}, out / "model.joblib")
(out / "metrics.json").write_text(json.dumps(metrics, indent=2))
print(json.dumps(metrics, indent=2))
