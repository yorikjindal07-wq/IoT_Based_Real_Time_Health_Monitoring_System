# Reproducible ML evaluation

First install the dependencies, then download a supported UCI dataset:

```text
pip install -r backend/requirements.txt
python ml/download_uci.py heart
```

The downloader writes `datasets/raw/heart.csv` and creates a binary column named `target`. Run a baseline model with:

```text
python ml/train_tabular.py --task heart --data datasets/raw/heart.csv --target target
```

The script uses a stratified train/test split and writes held-out metrics and the fitted pipeline under `ml/artifacts/<task>/`. Tune model parameters only with cross-validation within the training partition; keep the test partition untouched until final reporting.

For imbalanced screening outcomes, `train_tabular.py` selects the alert threshold from out-of-fold predictions on the training partition (default strategy: F1). It writes this value to `operating_point.json`; use it with `predict_proba` rather than assuming a 0.50 cutoff. Choose `--threshold-strategy balanced_accuracy` when false-positive and false-negative rates should receive equal weight. Do not use `accuracy` alone as a safety target: a model that flags no one can appear highly accurate when disease prevalence is low.

Do not optimise or advertise a single "best accuracy". For health screening, report prevalence, AUROC, PR-AUC, sensitivity/recall, specificity, F1, calibration and confidence intervals. Validate on a separate site and patient population before integration. ECG and fall models require subject-wise rather than row-wise splits.

## Full research pipeline

```text
# Download public, traceable sources. PTB-XL is 1.7 GB compressed.
python ml/acquire_datasets.py --datasets ptbxl,mitbih,wearable_stress,nhanes

# Build the three large public tabular cohorts and train screening baselines.
python ml/build_nhanes_cohorts.py
python ml/train_tabular.py --task heart --data datasets/processed/nhanes_heart.csv
python ml/train_tabular.py --task diabetes --data datasets/processed/nhanes_diabetes.csv
python ml/train_tabular.py --task stroke --data datasets/processed/nhanes_stroke.csv

# Train ECG baselines. PTB-XL uses its official patient-disjoint folds.
python ml/train_ecg_ptbxl.py
# Optional: train an enriched feature baseline on the PTB-XL+ companion data.
python ml/acquire_datasets.py --datasets ptbxl_plus
python ml/train_ecg_ptbxl_plus.py
python ml/train_ecg_mitbih.py

# Train stress/activity model using only hardware-compatible signals.
python ml/train_wearable_stress.py

# Fall dataset is manually obtained from its official source, then:
python ml/train_fall_sisfall.py --data datasets/raw/sisfall
```
