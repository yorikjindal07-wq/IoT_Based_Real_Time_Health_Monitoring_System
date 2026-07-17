# Training data registry

Do not put patient-identifiable or unlicensed health data in this repository. Download datasets only after accepting each provider's terms, record the version and licence, and keep raw files outside version control.

| Capability | Recommended source | Expected format | Notes |
|---|---|---|---|
| ECG rhythm classification | PTB-XL plus MIT-BIH | WFDB records | PTB-XL is the primary large corpus; split by patient, never by ECG segment. |
| Fall detection | SisFall Dataset | accelerometer/gyroscope CSV | Evaluate by subject, never by randomly mixing windows. This source needs a manual licence/availability check. |
| Heart, diabetes and stroke phenotype research | Multi-cycle CDC NHANES | public XPT files | Build a documented cohort from examination, lab and questionnaire files; retain cycle/weights. |
| Stress / activity classification | PhysioNet Wearable Device Dataset | BVP, acceleration, temperature, EDA | Train with only features compatible with the wearable, or document missing modalities. |
| Small teaching baselines | UCI Heart Disease; UCI Diabetes | tabular CSV | Useful only for smoke tests, not final claims. |

## Download the open, large sources

```text
python ml/acquire_datasets.py --datasets ptbxl,mitbih,wearable_stress,nhanes
```

PTB-XL downloads about 1.7 GB and requires roughly 5 GB free after extraction. The acquisition script deliberately does **not** download Kaggle data, because the data owner must authenticate with their own account and explicitly accept each dataset's terms. It also does not bypass MIMIC-IV access controls.

## Model-to-data map

- `arrhythmia`: PTB-XL for broad ECG classification, then validate against MIT-BIH. Note that PTB-XL is 12-lead while AD8232 is single-lead; collect local AD8232 calibration data before deployment.
- `fall`: SisFall plus locally collected MPU6050 windows. The final test must hold out people, not random rows.
- `stress/activity`: PhysioNet wearable stress dataset plus local data. This public source contains EDA, which your current hardware does not provide; do not include it as a deployment feature.
- `heart / diabetes / stroke`: Build separate cohorts from public NHANES components. These are screening-research models, never clinical diagnoses.
- `longitudinal risk forecast`: MIMIC-IV is the appropriate type of data but is credentialed; see its data-use agreement. Do not attempt to automate access.

For a later, clinically meaningful deterioration model, use credentialed **MIMIC-IV** only after the required PhysioNet training and data-use agreement; it is not bundled or auto-downloaded. It contains real critical-care and emergency-department records, but must never be treated as a general wearable population without external validation.

Official data pages: [PhysioNet](https://physionet.org/content/mitdb/1.0.0/), [SisFall](http://sistemic.udea.edu.co/en/investigacion/proyectos/english-falls/), [UCI Heart Disease](https://archive.ics.uci.edu/dataset/45/heart+disease), [UCI Diabetes](https://archive.ics.uci.edu/dataset/529/early+stage+diabetes+risk+prediction+dataset).

Place permitted source CSVs at `datasets/raw/<task>.csv`; they are ignored by Git. Never upload them to a public repository without checking the licence and consent constraints.
