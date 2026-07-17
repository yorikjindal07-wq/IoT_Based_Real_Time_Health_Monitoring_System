"""Prepare the Kaggle Framingham-derived 10-year CHD file for a prototype model.

The source is a community distribution, not an official FHS data release. Its
output is therefore stored as a candidate dataset and must not be presented as
clinically validated.
"""
from __future__ import annotations

import argparse
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument("--input", default="", help="Optional source CSV; otherwise the downloaded CSV is found automatically.")
parser.add_argument("--output", default=str(ROOT / "datasets" / "candidate" / "framingham_chd_10y.csv"))
args = parser.parse_args()

if args.input:
    source = Path(args.input)
else:
    candidates = sorted((ROOT / "datasets" / "raw" / "framingham").glob("*.csv"))
    if len(candidates) != 1:
        raise SystemExit("Expected exactly one CSV under datasets/raw/framingham. Use --input to choose the source file.")
    source = candidates[0]
raw = pd.read_csv(source)
mapping = {
    "age": "age", "male": "sex", "BMI": "bmi", "sysBP": "systolic_bp", "diaBP": "diastolic_bp",
    "glucose": "glucose_mg_dl", "totChol": "total_cholesterol", "currentSmoker": "smoking_status",
    "BPMeds": "bp_treatment", "diabetes": "baseline_diabetes", "prevalentHyp": "hypertension_reported",
}
missing = [source for source in mapping if source not in raw]
if missing:
    raise SystemExit(f"Unexpected Framingham file; missing columns: {', '.join(missing)}")
out = raw[list(mapping)].rename(columns=mapping)
# The dashboard uses 1=male and 2=female; the source uses male=1/female=0.
out["sex"] = raw["male"].map({1: 1, 0: 2})
out["baseline_chd"] = 0
out["followup_years"] = 10
out["event"] = raw["TenYearCHD"].astype(int)
out = out.dropna(subset=["age", "bmi", "systolic_bp", "diastolic_bp", "glucose_mg_dl", "total_cholesterol", "event"])
destination = Path(args.output); destination.parent.mkdir(parents=True, exist_ok=True)
out.to_csv(destination, index=False)
print(f"Prepared {len(out):,} candidate 10-year CHD rows from {source.name}: {destination}")
