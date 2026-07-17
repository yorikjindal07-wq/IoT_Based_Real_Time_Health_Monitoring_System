"""Leakage-resistant tabular model selection and held-out evaluation."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, average_precision_score, balanced_accuracy_score, brier_score_loss,
                             confusion_matrix, f1_score, precision_score, recall_score,
                             roc_auc_score)
from sklearn.model_selection import GridSearchCV, StratifiedKFold, cross_val_predict, train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

parser = argparse.ArgumentParser()
parser.add_argument("--task", required=True)
parser.add_argument("--data", required=True)
parser.add_argument("--target", default="target")
parser.add_argument("--random-state", type=int, default=42)
parser.add_argument("--threshold-strategy", choices=("f1", "balanced_accuracy", "accuracy"), default="f1",
                    help="Select the alert threshold from out-of-fold training predictions (default: f1).")
args = parser.parse_args()

frame = pd.read_csv(args.data).dropna(subset=[args.target])
X, y = frame.drop(columns=args.target), frame[args.target].astype(int)
if y.nunique() != 2:
    raise ValueError("Training data must contain a binary target with both classes.")
train_x, test_x, train_y, test_y = train_test_split(
    X, y, test_size=.20, stratify=y, random_state=args.random_state
)
numeric = train_x.select_dtypes(include="number").columns.tolist()
categorical = [column for column in train_x.columns if column not in numeric]
preprocess = ColumnTransformer([
    ("numeric", Pipeline([("impute", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), numeric),
    ("categorical", Pipeline([("impute", SimpleImputer(strategy="most_frequent")), ("onehot", OneHotEncoder(handle_unknown="ignore"))]), categorical),
])

# Inner CV chooses model complexity using PR-AUC, more informative than accuracy
# for rare medical outcomes. The hold-out test set remains untouched.
candidates = {
    "logistic": (LogisticRegression(max_iter=3000, class_weight="balanced", random_state=args.random_state), {"classifier__C": [0.1, 1.0, 10.0]}),
    "random_forest": (RandomForestClassifier(class_weight="balanced_subsample", n_jobs=-1, random_state=args.random_state), {"classifier__n_estimators": [400], "classifier__min_samples_leaf": [1, 3, 6], "classifier__max_features": ["sqrt", 0.6]}),
    "extra_trees": (ExtraTreesClassifier(class_weight="balanced", n_jobs=-1, random_state=args.random_state), {"classifier__n_estimators": [400], "classifier__min_samples_leaf": [1, 3, 6], "classifier__max_features": ["sqrt", 0.6]}),
}
cv = StratifiedKFold(n_splits=5, shuffle=True, random_state=args.random_state)
searches = {}
for name, (classifier, parameters) in candidates.items():
    pipeline = Pipeline([("preprocess", preprocess), ("classifier", classifier)])
    searches[name] = GridSearchCV(pipeline, parameters, scoring="average_precision", cv=cv, n_jobs=-1, refit=True)
    searches[name].fit(train_x, train_y)
best_name, best = max(searches.items(), key=lambda item: item[1].best_score_)

# A class-weighted model's default 0.50 cutoff is rarely the best operating
# point for an imbalanced screening dataset. Select a cutoff using only
# out-of-fold predictions from the training partition; the test set stays
# untouched until this final evaluation.
oof_probability = cross_val_predict(
    best.best_estimator_, train_x, train_y, cv=cv, method="predict_proba", n_jobs=-1
)[:, 1]
thresholds = np.linspace(.01, .99, 99)
scorers = {
    "f1": lambda prediction: f1_score(train_y, prediction, zero_division=0),
    "balanced_accuracy": lambda prediction: balanced_accuracy_score(train_y, prediction),
    "accuracy": lambda prediction: accuracy_score(train_y, prediction),
}
threshold, oof_score = max(
    ((float(candidate), float(scorers[args.threshold_strategy](oof_probability >= candidate))) for candidate in thresholds),
    key=lambda pair: (pair[1], -pair[0]),
)
probability = best.predict_proba(test_x)[:, 1]
prediction = (probability >= threshold).astype(int)
tn, fp, fn, tp = confusion_matrix(test_y, prediction, labels=[0, 1]).ravel()
metrics = {
    "dataset": str(args.data), "task": args.task, "n_train": len(train_x), "n_test": len(test_x),
    "test_prevalence": float(test_y.mean()), "selected_model": best_name, "inner_cv_pr_auc": float(best.best_score_),
    "threshold_strategy": args.threshold_strategy, "selected_threshold": threshold, "inner_cv_threshold_score": oof_score,
    "test_accuracy": accuracy_score(test_y, prediction), "test_precision": precision_score(test_y, prediction, zero_division=0),
    "test_recall_sensitivity": recall_score(test_y, prediction, zero_division=0), "test_specificity": tn / (tn + fp) if tn + fp else None,
    "test_f1": f1_score(test_y, prediction, zero_division=0), "test_balanced_accuracy": balanced_accuracy_score(test_y, prediction), "test_auroc": roc_auc_score(test_y, probability),
    "test_pr_auc": average_precision_score(test_y, probability), "test_brier_score": brier_score_loss(test_y, probability),
    "confusion_matrix": {"tn": int(tn), "fp": int(fp), "fn": int(fn), "tp": int(tp)},
}
out = Path("ml/artifacts") / args.task
out.mkdir(parents=True, exist_ok=True)
joblib.dump(best.best_estimator_, out / "model.joblib")
(out / "metrics.json").write_text(json.dumps(metrics, indent=2))
(out / "operating_point.json").write_text(json.dumps({"threshold": threshold, "strategy": args.threshold_strategy}, indent=2))
print(json.dumps(metrics, indent=2))
