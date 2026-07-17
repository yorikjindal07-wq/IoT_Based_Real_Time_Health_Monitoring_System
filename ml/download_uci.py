"""Download and prepare approved UCI datasets for VitalWatch experiments.

Usage: python ml/download_uci.py heart
       python ml/download_uci.py diabetes
"""
import argparse
from pathlib import Path

from ucimlrepo import fetch_ucirepo

SOURCES = {
    "heart": 45,
    "diabetes": 529,
}

parser = argparse.ArgumentParser()
parser.add_argument("dataset", choices=SOURCES)
args = parser.parse_args()

dataset = fetch_ucirepo(id=SOURCES[args.dataset])
features = dataset.data.features.copy()
labels = dataset.data.targets.copy()
if labels.shape[1] != 1:
    raise ValueError("Expected one target column from UCI.")

target = labels.iloc[:, 0]
if args.dataset == "heart":
    # UCI's num=1..4 means disease present; make a binary screening label.
    target = (target.astype(float) > 0).astype(int)
else:
    # UCI's diabetes labels are Yes/No; normalise to 1/0.
    target = target.astype(str).str.strip().str.lower().map({
        "yes": 1, "no": 0, "positive": 1, "negative": 0,
    })
    if target.isna().any():
        raise ValueError("Unexpected diabetes target values.")

features["target"] = target
output = Path("datasets/raw") / f"{args.dataset}.csv"
output.parent.mkdir(parents=True, exist_ok=True)
features.to_csv(output, index=False)
print(f"Saved {len(features)} rows to {output}. Use target column: target")
