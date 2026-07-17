"""Create reproducible heart, diabetes and stroke screening cohorts from NHANES.

Run after `python ml/acquire_datasets.py --datasets nhanes`.
Outputs datasets/processed/nhanes_{heart,diabetes,stroke}.csv.

The labels describe reported or measured *existing* conditions. They are research
screening targets, not prospective diagnoses and not a clinical risk calculator.
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "datasets" / "raw" / "nhanes"
OUT = ROOT / "datasets" / "processed"

COMPONENTS = ("DEMO", "BMX", "BPX", "BPQ", "DIQ", "MCQ", "GLU", "TCHOL", "HDL")
SUPPORTED_CYCLES = ("2011-2012", "2013-2014", "2015-2016", "2017-2018")


def read_component(cycle_dir: Path, component: str) -> pd.DataFrame:
    paths = list(cycle_dir.glob(f"{component}_*.XPT")) + list(cycle_dir.glob(f"P_{component}.XPT"))
    if len(paths) != 1:
        raise FileNotFoundError(f"Expected one {component} file in {cycle_dir}")
    xport_header = b"HEADER RECORD*******LIBRARY"
    if not paths[0].read_bytes()[:len(xport_header)].startswith(xport_header):
        raise ValueError(
            f"{paths[0]} is not an NHANES XPORT file. Re-run: "
            "python ml/acquire_datasets.py --datasets nhanes"
        )
    frame = pd.read_sas(paths[0], format="xport", encoding="utf-8")
    frame.columns = [str(column).upper() for column in frame.columns]
    return frame


def mean_of(frame: pd.DataFrame, names: list[str]) -> pd.Series:
    available = [name for name in names if name in frame]
    return frame[available].apply(pd.to_numeric, errors="coerce").mean(axis=1) if available else pd.Series(index=frame.index, dtype=float)


def yes(value: pd.Series) -> pd.Series:
    """NHANES yes/no fields use 1=yes and 2=no; other codes mean missing."""
    numeric = pd.to_numeric(value, errors="coerce")
    return numeric.map({1: 1, 2: 0})


def build_cycle(cycle_dir: Path) -> pd.DataFrame:
    tables = {name: read_component(cycle_dir, name) for name in COMPONENTS}
    base = tables["DEMO"][["SEQN", "RIDAGEYR", "RIAGENDR"]].copy()
    base = base.rename(columns={"RIDAGEYR": "age", "RIAGENDR": "sex"})
    for name in ("BMX", "BPX", "BPQ", "DIQ", "MCQ", "GLU", "TCHOL", "HDL"):
        base = base.merge(tables[name], on="SEQN", how="left", suffixes=("", f"_{name}"))

    base["bmi"] = pd.to_numeric(base.get("BMXBMI"), errors="coerce")
    base["systolic_bp"] = mean_of(base, ["BPXSY1", "BPXSY2", "BPXSY3", "BPXSY4"])
    base["diastolic_bp"] = mean_of(base, ["BPXDI1", "BPXDI2", "BPXDI3", "BPXDI4"])
    base["glucose_mg_dl"] = pd.to_numeric(base.get("LBXGLU"), errors="coerce")
    base["total_cholesterol"] = pd.to_numeric(base.get("LBXTC"), errors="coerce")
    base["hdl_cholesterol"] = pd.to_numeric(base.get("LBDHDD"), errors="coerce")
    base["hypertension_reported"] = yes(base.get("BPQ020", pd.Series(index=base.index, dtype=float)))

    diabetes = yes(base.get("DIQ010", pd.Series(index=base.index, dtype=float)))
    stroke = yes(base.get("MCQ160F", pd.Series(index=base.index, dtype=float)))
    heart_columns = ["MCQ160B", "MCQ160C", "MCQ160D", "MCQ160E"]
    heart_answers = pd.concat([yes(base.get(column, pd.Series(index=base.index, dtype=float))) for column in heart_columns], axis=1)
    heart = heart_answers.max(axis=1, skipna=True)

    features = ["age", "sex", "bmi", "systolic_bp", "diastolic_bp", "glucose_mg_dl", "total_cholesterol", "hdl_cholesterol", "hypertension_reported"]
    output = base[features].copy()
    output["heart_target"] = heart
    output["diabetes_target"] = diabetes
    output["stroke_target"] = stroke
    output["survey_cycle"] = cycle_dir.name
    return output[output["age"] >= 18]


if not RAW.exists():
    raise SystemExit("NHANES files not found. Run: python ml/acquire_datasets.py --datasets nhanes")

cycles = [build_cycle(RAW / cycle) for cycle in SUPPORTED_CYCLES if (RAW / cycle).is_dir()]
if not cycles:
    raise SystemExit("No NHANES cycle directories found.")
combined = pd.concat(cycles, ignore_index=True)
OUT.mkdir(parents=True, exist_ok=True)
features = [column for column in combined if column not in {"heart_target", "diabetes_target", "stroke_target"}]
for task in ("heart", "diabetes", "stroke"):
    target = f"{task}_target"
    cohort = combined[features + [target]].dropna(subset=[target]).rename(columns={target: "target"})
    cohort.to_csv(OUT / f"nhanes_{task}.csv", index=False)
    print(f"{task}: {len(cohort):,} labelled adults -> {OUT / f'nhanes_{task}.csv'}")
