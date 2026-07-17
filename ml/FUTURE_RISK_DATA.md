# Future-risk model data status

Future-risk models require longitudinal cohorts: participants must be disease-free at baseline and have an observed disease outcome after a defined follow-up period. Cross-sectional datasets and Kaggle copies with unclear provenance are not accepted by `train_future_risk.py`.

## Download and train commands

The project includes a reproducible **prototype-only** heart-data download. It uses a community Kaggle distribution of Framingham-derived data, not an official FHS release. Create a Kaggle API token at `https://www.kaggle.com/settings`, save `kaggle.json` in `$HOME/.kaggle`, then run from the project root:

```powershell
.\ml\download_future_risk_datasets.ps1
python ml\train_future_risk.py --task heart_10y --data datasets\candidate\framingham_chd_10y.csv --event-column event --followup-column followup_years --baseline-column baseline_chd --features age,sex,bmi,systolic_bp,diastolic_bp,glucose_mg_dl,total_cholesterol,smoking_status,bp_treatment
```

The resulting model is only a prototype because the community file does not provide the official FHS access, complete censoring information, or external validation. Do not label it high-accuracy or use it for patient diagnosis.

For diabetes and stroke, download the approved longitudinal files after access is granted, place them in `datasets/approved/`, and train as follows:

```powershell
python ml\train_future_risk.py --task diabetes_3y --data datasets\approved\diabetes_3y.csv --event-column event --followup-column followup_years --baseline-column baseline_diabetes
python ml\train_future_risk.py --task diabetes_5y --data datasets\approved\diabetes_5y.csv --event-column event --followup-column followup_years --baseline-column baseline_diabetes
python ml\train_future_risk.py --task stroke_5y --data datasets\approved\stroke_5y.csv --event-column event --followup-column followup_years --baseline-column baseline_stroke
python ml\train_future_risk.py --task stroke_10y --data datasets\approved\stroke_10y.csv --event-column event --followup-column followup_years --baseline-column baseline_stroke
```

| Model | Horizon | Approved source status | Required route |
| --- | --- | --- | --- |
| Coronary heart disease | 10 years | Framingham risk functions are public; individual-level FHS data requires repository access | Apply through FHS/dbGaP/BioLINCC |
| Type 2 diabetes | 3/5 years | DPP/DPPOS longitudinal outcomes are available by request | Request access through NIDDK Central Repository |
| Stroke | 5/10 years | Framingham stroke outcome data requires approved access | Apply through FHS/dbGaP/BioLINCC |

After approval, save each de-identified baseline cohort under `datasets/approved/`. Each file must include one row per participant and these columns:

```text
age,sex,bmi,systolic_bp,diastolic_bp,glucose_mg_dl,hba1c_pct,total_cholesterol,
hdl_cholesterol,smoking_status,bp_treatment,diabetes_family_history,waist_cm,
activity_minutes_week,baseline_disease,followup_years,event
```

Train only when the cohort has at least 1,000 eligible disease-free participants and both event classes:

```text
python ml/train_future_risk.py --task heart_10y --data datasets/approved/framingham_chd.csv --event-column event --followup-column followup_years --baseline-column baseline_disease
```

The script writes a calibrated model, feature schema, AUROC, PR-AUC, Brier score, and calibration curve under `ml/artifacts/future_risk/`. A model is not clinically deployable until it has external validation in the target population.
