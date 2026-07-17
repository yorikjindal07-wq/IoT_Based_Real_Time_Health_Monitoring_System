# ML datasets and retraining

The following datasets and trained artifacts are already present in this project:

| Capability | Dataset | Training command |
| --- | --- | --- |
| Heart disease screening | NHANES cohort | `python ml/train_tabular.py --task heart --data datasets/processed/nhanes_heart.csv` |
| Diabetes risk screening | NHANES cohort | `python ml/train_tabular.py --task diabetes --data datasets/processed/nhanes_diabetes.csv` |
| Stroke risk screening | NHANES cohort | `python ml/train_tabular.py --task stroke --data datasets/processed/nhanes_stroke.csv` |
| Arrhythmia research baseline | MIT-BIH Arrhythmia Database | `python ml/train_ecg_mitbih.py` |
| Arrhythmia research baseline | PTB-XL | `python ml/train_ecg_ptbxl.py` |
| Arrhythmia feature baseline | PTB-XL+ | `python ml/train_ecg_ptbxl_plus.py` |
| Stress/activity research baseline | PhysioNet wearable stress dataset | `python ml/train_wearable_stress.py` |

## Download or refresh the public datasets

Activate the project environment, then run:

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r backend\requirements.txt
python ml\acquire_datasets.py --datasets ptbxl,ptbxl_plus,mitbih,wearable_stress,nhanes
python ml\build_nhanes_cohorts.py
```

For the smaller UCI tabular data sources, use:

```powershell
python ml\download_uci.py heart
python ml\download_uci.py diabetes
```

## Included-model input policy

The heart, diabetes, and stroke models were trained on profile and clinical inputs: age, sex, BMI, systolic and diastolic blood pressure, glucose, total cholesterol, HDL cholesterol, and hypertension history. The dashboard asks the user for these values because the connected ESP32 does not measure them.

Heart rate, oxygen saturation, temperature, and the raw ECG signal are collected from the wearable for live monitoring and threshold alerts. They are not silently added to the tabular screening models, because those models were not trained with those features.

## Important data limitations

- Hypertension currently has a configurable threshold alert, not a trained prediction model. It requires systolic and diastolic readings from a blood-pressure monitor.
- Sleep-disorder detection has no dataset, training script, or model in this project. It needs an overnight labelled dataset and signals such as sleep duration, activity/actigraphy, and preferably validated heart-rate variability.
- The arrhythmia models require calibrated ECG waveform windows at the training sampling rate. The current firmware posts one raw ADC ECG value at a time, so it cannot safely run those models yet.
- The stress/activity model needs BVP and accelerometer windows in addition to temperature. Those features are not posted by the current firmware.
- The SisFall dataset for fall-model training must be obtained manually from its official source, then trained with `python ml\train_fall_sisfall.py --data datasets\raw\sisfall`.

All models and outputs are research/educational only and require clinical validation before use with real people.
