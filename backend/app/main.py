from __future__ import annotations

import json
import math
import os
import sqlite3
from base64 import b64encode
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import joblib
import pandas as pd
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator, model_validator

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "vitalwatch.db"
ARTIFACTS_DIR = ROOT / "ml" / "artifacts"


class ReadingIn(BaseModel):
    device_id: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    heart_rate: float | None = Field(default=None, ge=20, le=260)
    spo2: float | None = Field(default=None, ge=50, le=100)
    # DHT22 reports ambient temperature, whose valid operating range is wider
    # than a human body-temperature range. Keep the API compatible with the
    # connected sensor while alert rules still use the higher clinical-demo
    # threshold below.
    temperature_c: float | None = Field(default=None, ge=-40, le=80)
    ecg: float | None = Field(default=None, ge=0, le=4095)
    fall_detected: bool = False
    battery_pct: float | None = Field(default=None, ge=0, le=100)
    systolic_bp: float | None = Field(default=None, ge=50, le=260)
    diastolic_bp: float | None = Field(default=None, ge=30, le=160)
    blood_pressure_estimated: bool = False
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class ScreeningIn(BaseModel):
    """Inputs required by the NHANES research-screening models, not by the wearable."""
    age: float = Field(ge=18, le=120)
    sex: Literal[1, 2]
    bmi: float = Field(ge=10, le=100)
    systolic_bp: float = Field(ge=50, le=260)
    diastolic_bp: float = Field(ge=30, le=160)
    glucose_mg_dl: float = Field(ge=20, le=800)
    total_cholesterol: float = Field(ge=50, le=800)
    hdl_cholesterol: float = Field(ge=5, le=200)
    hypertension_reported: Literal[0, 1]
    survey_cycle: str = "2017-2018"

    @field_validator("sex", "hypertension_reported", mode="before")
    @classmethod
    def accept_html_select_values(cls, value):
        """Browser form controls submit select values as strings ("1"/"2")."""
        if isinstance(value, str):
            value = value.strip()
            if value in {"0", "1", "2"}:
                return int(value)
        return value

    @model_validator(mode="after")
    def validate_clinical_input_relationships(self):
        """Reject impossible combinations before they reach a research model."""
        if self.systolic_bp <= self.diastolic_bp:
            raise ValueError("Systolic BP must be higher than diastolic BP. Recheck the two values.")
        if self.hdl_cholesterol >= self.total_cholesterol:
            raise ValueError("HDL cholesterol must be lower than total cholesterol. Recheck the laboratory values.")
        if self.systolic_bp - self.diastolic_bp < 15:
            raise ValueError("The BP difference is unusually small. Recheck the blood-pressure measurement.")
        return self

class PatientIn(BaseModel):
    full_name: str = Field(min_length=2, max_length=120)
    date_of_birth: str | None = None
    sex: Literal[1, 2] | None = None
    phone: str | None = Field(default=None, max_length=40)
    device_id: str | None = Field(default=None, max_length=80)
    family_phone: str | None = Field(default=None, max_length=40)
    doctor_phone: str | None = Field(default=None, max_length=40)
    profile_photo: str | None = Field(default=None, max_length=2_000_000)


class PatientUpdateIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    date_of_birth: str | None = None
    sex: Literal[1, 2] | None = None
    phone: str | None = Field(default=None, max_length=40)
    device_id: str | None = Field(default=None, max_length=80)
    family_phone: str | None = Field(default=None, max_length=40)
    doctor_phone: str | None = Field(default=None, max_length=40)
    profile_photo: str | None = Field(default=None, max_length=2_000_000)

class AlertSettingsIn(BaseModel):
    heart_rate_low: float = Field(default=45, ge=20, le=200)
    heart_rate_high: float = Field(default=140, ge=40, le=260)
    spo2_low: float = Field(default=90, ge=50, le=100)
    # Alert settings are displayed and submitted in Fahrenheit. Readings are
    # retained internally in Celsius because that is what the DHT22 provides.
    temperature_low: float = Field(default=95.0, ge=-40, le=176)
    temperature_high: float = Field(default=101.3, ge=-40, le=176)
    systolic_low: float = Field(default=90, ge=50, le=180)
    systolic_high: float = Field(default=140, ge=80, le=260)
    diastolic_low: float = Field(default=60, ge=30, le=120)
    diastolic_high: float = Field(default=90, ge=40, le=160)

class PatientScreeningIn(ScreeningIn):
    patient_id: int


class HealthQuestionIn(BaseModel):
    device_id: str = Field(min_length=3, max_length=80)
    question: str = Field(min_length=2, max_length=800)


class SuppliedDatasetPredictionIn(BaseModel):
    """Native feature values for the separately trained supplied-data models."""
    features: dict[str, object]

class ConnectionManager:
    def __init__(self):
        self.connections: set[WebSocket] = set()

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.connections.add(websocket)

    def disconnect(self, websocket: WebSocket):
        self.connections.discard(websocket)

    async def broadcast(self, message: dict):
        stale = []
        for connection in self.connections:
            try:
                await connection.send_json(message)
            except Exception:
                stale.append(connection)
        for connection in stale:
            self.disconnect(connection)


manager = ConnectionManager()


def db() -> sqlite3.Connection:
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


@lru_cache(maxsize=3)
def load_screening_model(task: str):
    path = ARTIFACTS_DIR / task / "model.joblib"
    if not path.exists():
        raise HTTPException(503, f"The {task} model has not been trained yet.")
    return joblib.load(path)


def screening_threshold(task: str) -> float:
    path = ARTIFACTS_DIR / task / "operating_point.json"
    if not path.exists():
        return .5
    return float(json.loads(path.read_text())["threshold"])


def run_screening_model(task: str, inputs: dict) -> dict:
    """Run the saved pipeline using exactly the feature schema used in training."""
    model = load_screening_model(task)
    expected = list(getattr(model, "feature_names_in_", inputs.keys()))
    missing = [name for name in expected if name not in inputs]
    if missing:
        raise HTTPException(422, f"The trained {task} model needs: {', '.join(missing)}")
    frame = pd.DataFrame([{name: inputs[name] for name in expected}], columns=expected)
    probability = float(model.predict_proba(frame)[0, 1])
    threshold = screening_threshold(task)
    metrics_path = ARTIFACTS_DIR / task / "metrics.json"
    metrics = json.loads(metrics_path.read_text()) if metrics_path.exists() else {}
    return {"probability": probability, "threshold": threshold, "screen_positive": probability >= threshold,
            "model_check": {"schema_matched": True, "dataset": metrics.get("dataset", "unknown"), "selected_model": metrics.get("selected_model", "saved pipeline"), "held_out_auroc": metrics.get("test_auroc"), "held_out_pr_auc": metrics.get("test_pr_auc"), "purpose": "NHANES research screen for an existing reported or measured condition; it is not a future-risk prediction or a diagnosis."}}


def run_supplied_dataset_model(task: str, inputs: dict) -> dict:
    """Predict with a supplied-data artifact without mixing schemas with live models."""
    model_task = f"supplied_{task}"
    model = load_screening_model(model_task)
    expected = list(getattr(model, "feature_names_in_", []))
    missing = [name for name in expected if name not in inputs]
    if missing:
        raise HTTPException(422, f"The supplied {task} model needs: {', '.join(missing)}")
    frame = pd.DataFrame([{name: inputs[name] for name in expected}], columns=expected)
    probability = float(model.predict_proba(frame)[0, 1])
    metrics_path = ARTIFACTS_DIR / model_task / "metrics.json"
    metrics = json.loads(metrics_path.read_text()) if metrics_path.exists() else {}
    return {"probability": probability, "screen_positive": probability >= .5,
            "model_check": {"schema_matched": True, "dataset": metrics.get("source_file", "unknown"),
                            "held_out_auroc": metrics.get("held_out_auroc"), "held_out_pr_auc": metrics.get("held_out_pr_auc"),
                            "purpose": "Research-only dataset-specific prediction; not a diagnosis or clinical decision."}}


def initialise_db() -> None:
    with db() as connection:
        connection.executescript("""
        CREATE TABLE IF NOT EXISTS readings (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id TEXT NOT NULL,
          timestamp TEXT NOT NULL,
          heart_rate REAL, spo2 REAL, temperature_c REAL, ecg REAL,
          fall_detected INTEGER NOT NULL DEFAULT 0, battery_pct REAL,
          systolic_bp REAL, diastolic_bp REAL,
          blood_pressure_estimated INTEGER NOT NULL DEFAULT 0,
          latitude REAL, longitude REAL
        );
        CREATE INDEX IF NOT EXISTS idx_readings_device_time ON readings(device_id, timestamp DESC);
        CREATE TABLE IF NOT EXISTS alerts (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          device_id TEXT NOT NULL, timestamp TEXT NOT NULL,
          severity TEXT NOT NULL, code TEXT NOT NULL, message TEXT NOT NULL,
          acknowledged INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS alert_settings (
          device_id TEXT PRIMARY KEY, heart_rate_low REAL NOT NULL, heart_rate_high REAL NOT NULL,
          spo2_low REAL NOT NULL, temperature_high REAL NOT NULL, systolic_high REAL NOT NULL,
          diastolic_high REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS notification_outbox (
          id INTEGER PRIMARY KEY AUTOINCREMENT, alert_id INTEGER NOT NULL, recipient_role TEXT NOT NULL,
          recipient_phone TEXT NOT NULL, location_text TEXT, message TEXT NOT NULL, timestamp TEXT NOT NULL,
          delivery_status TEXT NOT NULL DEFAULT 'queued'
        );
        CREATE TABLE IF NOT EXISTS patients (
          id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL,
          date_of_birth TEXT, sex INTEGER, phone TEXT, device_id TEXT,
          profile_photo TEXT, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS screening_records (
          id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER NOT NULL,
          task TEXT NOT NULL, inputs_json TEXT NOT NULL, probability REAL NOT NULL,
          threshold REAL NOT NULL, screen_positive INTEGER NOT NULL, timestamp TEXT NOT NULL
        );
        """)
        for statement in (
            "ALTER TABLE readings ADD COLUMN systolic_bp REAL", "ALTER TABLE readings ADD COLUMN diastolic_bp REAL",
            "ALTER TABLE readings ADD COLUMN blood_pressure_estimated INTEGER NOT NULL DEFAULT 0",
            "ALTER TABLE readings ADD COLUMN latitude REAL", "ALTER TABLE readings ADD COLUMN longitude REAL",
            "ALTER TABLE patients ADD COLUMN family_phone TEXT", "ALTER TABLE patients ADD COLUMN doctor_phone TEXT",
            "ALTER TABLE patients ADD COLUMN profile_photo TEXT",
            "ALTER TABLE alert_settings ADD COLUMN temperature_low REAL NOT NULL DEFAULT 35.0",
            "ALTER TABLE alert_settings ADD COLUMN systolic_low REAL NOT NULL DEFAULT 90",
            "ALTER TABLE alert_settings ADD COLUMN diastolic_low REAL NOT NULL DEFAULT 60",
            "ALTER TABLE notification_outbox ADD COLUMN provider_response TEXT",
        ):
            try: connection.execute(statement)
            except sqlite3.OperationalError: pass
        # Early versions enforced one device per patient. A household wearable
        # may now be shared, so migrate the SQLite table once while preserving IDs.
        schema = connection.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='patients'").fetchone()["sql"]
        if "DEVICE_ID TEXT UNIQUE" in schema.upper():
            connection.executescript("""
            CREATE TABLE patients_shared (id INTEGER PRIMARY KEY AUTOINCREMENT, full_name TEXT NOT NULL, date_of_birth TEXT, sex INTEGER, phone TEXT, device_id TEXT, family_phone TEXT, doctor_phone TEXT, profile_photo TEXT, created_at TEXT NOT NULL);
            INSERT INTO patients_shared(id,full_name,date_of_birth,sex,phone,device_id,family_phone,doctor_phone,profile_photo,created_at) SELECT id,full_name,date_of_birth,sex,phone,device_id,family_phone,doctor_phone,profile_photo,created_at FROM patients;
            DROP TABLE patients;
            ALTER TABLE patients_shared RENAME TO patients;
            """)


DEFAULT_ALERT_SETTINGS = {"heart_rate_low": 45, "heart_rate_high": 140, "spo2_low": 90, "temperature_low": 35.0, "temperature_high": 38.5, "systolic_low": 90, "systolic_high": 140, "diastolic_low": 60, "diastolic_high": 90}

def settings_for(device_id: str) -> dict:
    with db() as connection: row = connection.execute("SELECT * FROM alert_settings WHERE device_id=?", (device_id,)).fetchone()
    return dict(row) if row else {"device_id": device_id, **DEFAULT_ALERT_SETTINGS}


def celsius_to_fahrenheit(value: float | None) -> float | None:
    return round(value * 9 / 5 + 32, 1) if value is not None else None


def fahrenheit_to_celsius(value: float) -> float:
    return (value - 32) * 5 / 9


def display_reading(row: dict) -> dict:
    result = dict(row)
    result["temperature_f"] = celsius_to_fahrenheit(result.get("temperature_c"))
    return result


def display_settings(device_id: str) -> dict:
    result = settings_for(device_id)
    result["temperature_low"] = celsius_to_fahrenheit(result["temperature_low"])
    result["temperature_high"] = celsius_to_fahrenheit(result["temperature_high"])
    return result

def alerts_for(reading: ReadingIn) -> list[dict]:
    # Safety limits are configurable per wearable. They are not clinical diagnoses.
    alerts = []; settings = settings_for(reading.device_id)
    if reading.fall_detected:
        alerts.append(("high", "FALL", "Possible fall detected. Check the wearer immediately."))
    if reading.spo2 is not None and reading.spo2 < settings["spo2_low"]:
        severity = "critical" if reading.spo2 < 85 else "high"
        alerts.append((severity, "LOW_SPO2", f"Oxygen saturation is {reading.spo2:.0f}% (limit {settings['spo2_low']:.0f}%)."))
    if reading.heart_rate is not None and (reading.heart_rate < settings["heart_rate_low"] or reading.heart_rate > settings["heart_rate_high"]):
        alerts.append(("critical", "CRITICAL_HEART_RATE", "Critical heart-rate reading is outside the configured safe range."))
    if reading.temperature_c is not None:
        fahrenheit = reading.temperature_c * 9 / 5 + 32
        if reading.temperature_c >= settings["temperature_high"]:
            alerts.append(("high", "HIGH_TEMPERATURE", f"Temperature is {fahrenheit:.1f} °F (high limit {settings['temperature_high'] * 9 / 5 + 32:.1f} °F)."))
        elif reading.temperature_c <= settings["temperature_low"]:
            alerts.append(("high", "LOW_TEMPERATURE", f"Temperature is {fahrenheit:.1f} °F (low limit {settings['temperature_low'] * 9 / 5 + 32:.1f} °F)."))
    # Derived values are for prototype display only. Only a reading from a
    # real, validated BP device may produce blood-pressure alerts.
    if not reading.blood_pressure_estimated and ((reading.systolic_bp is not None and reading.systolic_bp >= settings["systolic_high"]) or (reading.diastolic_bp is not None and reading.diastolic_bp >= settings["diastolic_high"])):
        alerts.append(("high", "HIGH_BLOOD_PRESSURE", "Blood pressure is above the configured safety limit."))
    if not reading.blood_pressure_estimated and ((reading.systolic_bp is not None and reading.systolic_bp <= settings["systolic_low"]) or (reading.diastolic_bp is not None and reading.diastolic_bp <= settings["diastolic_low"])):
        alerts.append(("high", "LOW_BLOOD_PRESSURE", "Blood pressure is below the configured safety limit."))
    return [{"severity": x[0], "code": x[1], "message": x[2]} for x in alerts]


def deliver_sms(notification_id: int) -> None:
    """Deliver one queued alert through Twilio when credentials are configured.

    Without credentials messages deliberately remain queued, so no patient data
    is sent to an unconfigured third party during development.
    """
    with db() as connection:
        notice = connection.execute("SELECT * FROM notification_outbox WHERE id=?", (notification_id,)).fetchone()
    if not notice:
        return
    sid, token, sender = os.getenv("TWILIO_ACCOUNT_SID"), os.getenv("TWILIO_AUTH_TOKEN"), os.getenv("TWILIO_FROM_NUMBER")
    if not all((sid, token, sender)):
        return
    try:
        data = urlencode({"To": notice["recipient_phone"], "From": sender, "Body": notice["message"]}).encode()
        auth = b64encode(f"{sid}:{token}".encode()).decode()
        request = Request(f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json", data=data, headers={"Authorization": f"Basic {auth}", "Content-Type": "application/x-www-form-urlencoded"}, method="POST")
        with urlopen(request, timeout=10) as response:
            provider_response = response.read().decode()[:500]
        with db() as connection:
            connection.execute("UPDATE notification_outbox SET delivery_status='sent', provider_response=? WHERE id=?", (provider_response, notification_id))
    except Exception as error:
        with db() as connection:
            connection.execute("UPDATE notification_outbox SET delivery_status='failed', provider_response=? WHERE id=?", (str(error)[:500], notification_id))


# This intelligence layer is intentionally transparent and local.  It learns a
# wearable's own recent baseline; it is not a diagnostic model or a replacement
# for clinician-configured safety limits.
VITALS = ("heart_rate", "spo2", "temperature_c", "systolic_bp", "diastolic_bp")


def device_rows(device_id: str, limit: int = 2000) -> list[dict]:
    with db() as connection:
        rows = connection.execute(
            "SELECT * FROM readings WHERE device_id=? ORDER BY timestamp DESC LIMIT ?",
            (device_id, limit),
        ).fetchall()
    return [dict(row) for row in reversed(rows)]


def mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def baseline_for(rows: list[dict]) -> dict:
    """Return a robust, per-device baseline using the oldest 70% of readings."""
    training = rows[:max(1, int(len(rows) * .7))]
    metrics = {}
    for vital in VITALS:
        values = sorted(float(row[vital]) for row in training if row.get(vital) is not None)
        if len(values) < 12:
            continue
        mid = len(values) // 2
        median = values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2
        deviations = sorted(abs(value - median) for value in values)
        mad = deviations[mid] if len(deviations) % 2 else (deviations[mid - 1] + deviations[mid]) / 2
        # A small floor prevents a stable sensor signal from producing extreme z-scores.
        metrics[vital] = {"baseline": round(median, 2), "variation": round(max(mad * 1.4826, 0.4), 2), "samples": len(values)}
    return metrics


def deviation(value: float | None, profile: dict | None) -> float | None:
    if value is None or not profile:
        return None
    return (float(value) - profile["baseline"]) / profile["variation"]


def trend_forecast(rows: list[dict], vital: str) -> dict | None:
    points = [(index, float(row[vital])) for index, row in enumerate(rows[-80:]) if row.get(vital) is not None]
    if len(points) < 8:
        return None
    x_bar, y_bar = mean([point[0] for point in points]), mean([point[1] for point in points])
    denominator = sum((x - x_bar) ** 2 for x, _ in points)
    slope = sum((x - x_bar) * (y - y_bar) for x, y in points) / denominator if denominator else 0
    # Forecast one representative observation window ahead, not a clinical prediction.
    next_value = y_bar + slope * (len(points) + 1 - x_bar)
    return {"current": round(points[-1][1], 1), "next_window": round(next_value, 1), "direction": "rising" if slope > .03 else "falling" if slope < -.03 else "steady"}


def long_term_forecast(rows: list[dict], vital: str) -> dict:
    points = []
    for row in rows:
        if row.get(vital) is None:
            continue
        try:
            timestamp = datetime.fromisoformat(row["timestamp"])
            points.append((timestamp.timestamp() / 86400, float(row[vital])))
        except (TypeError, ValueError):
            continue
    if len(points) < 24:
        return {"available": False, "reason": "At least 24 readings are needed before an experimental trend projection is shown."}
    coverage_hours = (points[-1][0] - points[0][0]) * 24
    if coverage_hours < 6:
        return {"available": False, "reason": f"Only {coverage_hours:.1f} hours of history are available. Collect data across normal days and nights before interpreting a weekly trend."}
    x_bar, y_bar = mean([point[0] for point in points]), mean([point[1] for point in points])
    denominator = sum((x - x_bar) ** 2 for x, _ in points)
    slope = sum((x - x_bar) * (y - y_bar) for x, y in points) / denominator if denominator else 0
    current = points[-1][1]
    # Keep a simple demo projection within plausible sensor bounds.
    bounds = {"heart_rate": (20, 260), "spo2": (50, 100), "temperature_c": (-40, 80)}[vital]
    project = lambda days: round(max(bounds[0], min(bounds[1], current + slope * days)), 1)
    return {"available": True, "current": round(current, 1), "one_week": project(7), "two_weeks": project(14), "direction": "rising" if slope > .03 else "falling" if slope < -.03 else "steady", "coverage_hours": round(coverage_hours, 1), "warning": "Experimental mathematical trend projection from this device's history; it is not a clinical prediction."}


def build_insights(device_id: str) -> dict:
    rows = device_rows(device_id)
    if not rows:
        raise HTTPException(404, "No readings for this device")
    latest, twin = rows[-1], baseline_for(rows)
    readiness = min(100, round(len(rows) / 50 * 100))
    factors: list[dict] = []
    penalties = {"heart": 0.0, "oxygen": 0.0, "temperature": 0.0, "recovery": 0.0, "stress": 0.0}
    labels = {"heart_rate": "Resting heart rate", "spo2": "Oxygen saturation", "temperature_c": "Temperature", "systolic_bp": "Systolic blood pressure", "diastolic_bp": "Diastolic blood pressure"}
    for vital, profile in twin.items():
        z = deviation(latest.get(vital), profile)
        if z is None:
            continue
        change = (float(latest[vital]) - profile["baseline"]) / profile["baseline"] * 100
        if abs(z) >= 1.5:
            direction = "above" if change > 0 else "below"
            factors.append({"metric": vital, "label": labels[vital], "change_pct": round(change), "direction": direction, "strength": "high" if abs(z) >= 2.5 else "moderate"})
        amount = min(28, max(0, abs(z) - .5) * 7)
        if vital in ("heart_rate", "systolic_bp", "diastolic_bp"):
            penalties["heart"] += amount
            penalties["stress"] += amount * .65
        elif vital == "spo2" and z < 0:
            penalties["oxygen"] += amount * 1.5
            penalties["recovery"] += amount
        elif vital == "temperature_c":
            penalties["temperature"] += amount
            penalties["recovery"] += amount * .7
    if latest.get("fall_detected"):
        factors.insert(0, {"metric": "fall", "label": "Possible fall", "change_pct": None, "direction": "detected", "strength": "high"})
    subscores = {name: max(0, min(100, round(100 - value))) for name, value in penalties.items()}
    subscores["activity"] = 70 if latest.get("fall_detected") else 85
    health_score = round(sum(subscores.values()) / len(subscores))
    context = "possible fall" if latest.get("fall_detected") else "resting / low movement (inferred)"
    emergency_points = (45 if latest.get("fall_detected") else 0) + (35 if latest.get("spo2") is not None and latest["spo2"] < 90 else 0) + (25 if latest.get("heart_rate") is not None and (latest["heart_rate"] < 45 or latest["heart_rate"] > 140) else 0) + min(20, len([factor for factor in factors if factor["strength"] == "high"]) * 8)
    emergency_probability = min(99, emergency_points)
    emergency_level = "critical" if emergency_probability >= 70 else "monitor" if emergency_probability >= 35 else "low"
    summary_bits = []
    if factors:
        summary_bits.extend(f"{factor['label']} is {factor['direction']} your personal baseline" for factor in factors[:2])
    else:
        summary_bits.append("Current readings are close to the learned personal baseline")
    recommendations = ["Continue routine monitoring and follow your clinician's existing care plan."]
    if any(factor["metric"] == "heart_rate" and factor["direction"] == "above" for factor in factors): recommendations.insert(0, "Consider a lighter activity day and recheck after resting.")
    if any(factor["metric"] == "spo2" and factor["direction"] == "below" for factor in factors): recommendations.insert(0, "Repeat the oxygen reading with a warm, still finger; seek clinical advice if it remains low.")
    forecasts = {vital: result for vital in ("heart_rate", "spo2", "temperature_c") if (result := trend_forecast(rows, vital))}
    long_term = {vital: long_term_forecast(rows, vital) for vital in ("heart_rate", "spo2", "temperature_c")}
    return {
        "device_id": device_id, "generated_at": datetime.now(timezone.utc).isoformat(),
        "disclaimer": "Wellbeing decision support only. This transparent baseline analysis is not a diagnosis or emergency-dispatch system.",
        "digital_twin": {"readiness_pct": readiness, "sample_count": len(rows), "metrics": twin},
        "health_score": {"score": health_score, "subscores": subscores}, "explainability": factors,
        "context": context, "forecast": forecasts, "long_term_forecast": long_term,
        "daily_summary": {"headline": "; ".join(summary_bits) + ".", "recommendations": recommendations},
        "recovery_index": subscores["recovery"],
        "emergency_assessment": {"level": emergency_level, "probability": emergency_probability, "reason": "Combines fall event, oxygen, configured safety-range heart rate, and personal-baseline deviations. It never contacts emergency services automatically."},
    }


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialise_db()
    yield


app = FastAPI(title="VitalWatch API", version="0.1.0", lifespan=lifespan)

@app.middleware("http")
async def prevent_dashboard_asset_caching(request, call_next):
    """Ensure browser clients receive the current prediction-dashboard UI."""
    response = await call_next(request)
    if request.url.path in {"/", "/index.html", "/app.js"}:
        response.headers["Cache-Control"] = "no-store"
    return response
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:8000"], allow_methods=["*"], allow_headers=["*"])


@app.get("/api/v1/health")
def health():
    return {"status": "ok", "service": "vitalwatch"}


@app.get("/api/v1/models")
def model_status():
    """Describe trained research models and prevent incompatible device inference."""
    screening = []
    for task in ("heart", "diabetes", "stroke"):
        available = (ARTIFACTS_DIR / task / "model.joblib").exists()
        screening.append({
            "name": task, "available": available,
            "required_inputs": ["age", "sex", "bmi", "blood pressure", "glucose", "cholesterol", "hypertension history"],
            "hardware_compatible": False,
            "note": "Requires a profile and clinical/laboratory inputs; it must not be run from wearable telemetry alone.",
        })
    return {
        "screening_models": screening,
        "ecg_models": {
            "available": (ARTIFACTS_DIR / "arrhythmia_mitbih" / "model.joblib").exists(),
            "hardware_compatible": False,
            "note": "The current ESP32 sends one ADC value per second. ECG inference needs calibrated, beat-centred waveform windows at the training sampling rate.",
        },
        "stress_model": {
            "available": (ARTIFACTS_DIR / "stress_activity" / "model.joblib").exists(),
            "hardware_compatible": False,
            "note": "Needs BVP and accelerometer windows in addition to temperature; the current firmware does not send those windows.",
        },
        "future_risk_models": [
            {"task": task, "available": (ARTIFACTS_DIR / "future_risk" / task / "model.joblib").exists(), "status": "requires approved longitudinal outcome data and external validation"}
            for task in ("heart_10y", "diabetes_3y", "diabetes_5y", "stroke_5y", "stroke_10y")
        ],
    }


@app.get("/api/v1/future-risk/status")
def future_risk_status():
    """Show which future-risk models have been legitimately trained."""
    tasks = ("heart_10y", "diabetes_3y", "diabetes_5y", "stroke_5y", "stroke_10y")
    result = []
    for task in tasks:
        folder = ARTIFACTS_DIR / "future_risk" / task
        metrics = json.loads((folder / "metrics.json").read_text()) if (folder / "metrics.json").exists() else None
        result.append({"task": task, "trained": (folder / "model.joblib").exists(), "metrics": metrics,
                       "next_step": "External validation is still required." if metrics else "Add an approved longitudinal dataset, then run ml/train_future_risk.py."})
    return {"models": result, "warning": "No future-risk result is returned until an approved longitudinal cohort has been trained and evaluated."}


@app.post("/api/v1/screening/{task}")
def screening_prediction(task: Literal["heart", "diabetes", "stroke"], inputs: ScreeningIn):
    """Run a research-screening model only after all required non-device inputs are supplied."""
    return {"task": task, **run_screening_model(task, inputs.model_dump()), "warning": "Research screening output only; it is not a diagnosis or emergency decision."}


@app.post("/api/v1/supplied-screening/{task}")
def supplied_dataset_prediction(task: Literal["heart", "diabetes", "stroke"], inputs: SuppliedDatasetPredictionIn):
    """Run one of the locally supplied-dataset models with its native features."""
    return {"task": task, **run_supplied_dataset_model(task, inputs.features),
            "warning": "Research-only output. It is not a diagnosis, treatment recommendation, or emergency decision."}

@app.post("/api/v1/patients", status_code=201)
def create_patient(patient: PatientIn):
    now = datetime.now(timezone.utc).isoformat()
    with db() as connection:
        cursor = connection.execute("INSERT INTO patients(full_name,date_of_birth,sex,phone,device_id,family_phone,doctor_phone,profile_photo,created_at) VALUES(?,?,?,?,?,?,?,?,?)", (*patient.model_dump().values(), now))
        row = connection.execute("SELECT * FROM patients WHERE id=?", (cursor.lastrowid,)).fetchone()
    return dict(row)

@app.get("/api/v1/patients")
def patients():
    with db() as connection: rows = connection.execute("SELECT * FROM patients ORDER BY full_name").fetchall()
    return [dict(row) for row in rows]

@app.get("/api/v1/patients/{patient_id}")
def patient(patient_id: int):
    with db() as connection: row = connection.execute("SELECT * FROM patients WHERE id=?", (patient_id,)).fetchone()
    if not row: raise HTTPException(404, "Patient not found")
    return dict(row)


@app.put("/api/v1/patients/{patient_id}")
def update_patient(patient_id: int, update: PatientUpdateIn):
    changes = update.model_dump(exclude_unset=True)
    if not changes:
        raise HTTPException(422, "Provide at least one profile field to update.")
    with db() as connection:
        if not connection.execute("SELECT 1 FROM patients WHERE id=?", (patient_id,)).fetchone():
            raise HTTPException(404, "Patient not found")
        fields = ", ".join(f"{name}=?" for name in changes)
        connection.execute(f"UPDATE patients SET {fields} WHERE id=?", (*changes.values(), patient_id))
        row = connection.execute("SELECT * FROM patients WHERE id=?", (patient_id,)).fetchone()
    return dict(row)

@app.post("/api/v1/patient-screening/{task}")
def patient_screening(task: Literal["heart", "diabetes", "stroke"], inputs: PatientScreeningIn):
    data = inputs.model_dump(); patient_id = data.pop("patient_id")
    with db() as connection:
        if not connection.execute("SELECT 1 FROM patients WHERE id=?", (patient_id,)).fetchone(): raise HTTPException(404, "Patient not found")
    prediction = run_screening_model(task, data); probability, threshold, positive = prediction["probability"], prediction["threshold"], prediction["screen_positive"]; now = datetime.now(timezone.utc).isoformat()
    task_name = {"heart": "heart disease", "diabetes": "diabetes", "stroke": "stroke"}[task]
    result = {"task": task, "patient_id": patient_id, "probability": probability, "threshold": threshold, "screen_positive": positive,
              "explanation": (f"This research screen is {'positive' if positive else 'negative'} at its study threshold. A positive screen does not mean you have {task_name}; it means the entered profile merits discussion with a qualified clinician. A negative screen does not rule it out."
                              if positive else f"This research screen is below its study threshold. It does not rule out {task_name}; continue routine care and discuss symptoms or concerns with a clinician."),
              "next_step": "Discuss a positive screen or any health concern with a qualified clinician. Seek urgent care only for severe symptoms such as chest pain, severe breathing difficulty, fainting, new one-sided weakness, or confusion.",
              "model_check": prediction["model_check"], "warning": "Research screening output only; it is not a diagnosis or emergency decision."}
    with db() as connection: connection.execute("INSERT INTO screening_records(patient_id,task,inputs_json,probability,threshold,screen_positive,timestamp) VALUES(?,?,?,?,?,?,?)", (patient_id,task,json.dumps(data),probability,threshold,result["screen_positive"],now))
    return result

@app.get("/api/v1/patients/{patient_id}/screenings")
def patient_screenings(patient_id: int):
    with db() as connection: rows = connection.execute("SELECT * FROM screening_records WHERE patient_id=? ORDER BY timestamp DESC", (patient_id,)).fetchall()
    return [dict(row) for row in rows]


@app.get("/api/v1/patients/{patient_id}/care-history")
def patient_care_history(patient_id: int, limit: int = 1000):
    """Patient-level longitudinal data for the dashboard history view."""
    with db() as connection:
        patient_row = connection.execute("SELECT * FROM patients WHERE id=?", (patient_id,)).fetchone()
        if not patient_row:
            raise HTTPException(404, "Patient not found")
        readings = connection.execute("SELECT * FROM readings WHERE device_id=? ORDER BY timestamp DESC LIMIT ?", (patient_row["device_id"], min(max(limit, 1), 5000))).fetchall() if patient_row["device_id"] else []
        screenings = connection.execute("SELECT * FROM screening_records WHERE patient_id=? ORDER BY timestamp DESC", (patient_id,)).fetchall()
    return {"patient": dict(patient_row), "readings": [display_reading(dict(row)) for row in reversed(readings)], "screenings": [dict(row) for row in screenings]}


@app.post("/api/v1/health-assistant")
def health_assistant(question: HealthQuestionIn):
    """Safety-first, data-grounded assistant; intentionally does not diagnose or prescribe."""
    insight = build_insights(question.device_id)
    latest = device_rows(question.device_id, 1)[-1]
    urgent = insight["emergency_assessment"]["level"] == "critical"
    lower_question = question.question.lower()
    if urgent:
        answer = "Your connected readings contain a high-priority warning. Contact local emergency services or an urgent-care professional now, especially if there is chest pain, severe breathing difficulty, fainting, confusion, or new weakness. Ask someone nearby to stay with the person."
    elif "temperature" in lower_question or "fever" in lower_question:
        value = celsius_to_fahrenheit(latest.get("temperature_c"))
        answer = f"The latest temperature is {value if value is not None else 'not available'} °F. Recheck with the sensor placed correctly and use a clinical thermometer if you feel unwell. Persistent fever, worsening symptoms, or a high-risk condition should be discussed with a clinician."
    elif "heart" in lower_question or "pulse" in lower_question:
        answer = f"The latest heart-rate reading is {latest.get('heart_rate', 'not available')} bpm. Heart rate varies with activity, stress, medication, and measurement quality. Rest for five minutes and repeat it; seek urgent care for concerning symptoms rather than relying on the number alone."
    elif "oxygen" in lower_question or "spo2" in lower_question or "breath" in lower_question:
        answer = f"The latest oxygen reading is {latest.get('spo2', 'not available')}%. Warm the finger, remain still, and repeat the reading if it seems unusual. Breathing difficulty, blue lips, confusion, or persistently low readings need urgent clinical assessment."
    else:
        answer = "I can explain the connected readings, trends, research screens, and alert messages. I cannot diagnose disease or prescribe treatment. Tell me which value or symptom concerns you, and include how the person feels."
    return {"answer": answer, "what_i_used": {"health_score": insight["health_score"]["score"], "context": insight["context"], "key_changes": insight["explainability"][:3]}, "safety_note": "This assistant is educational decision support, not a doctor or emergency service."}

@app.get("/api/v1/devices/{device_id}/status")
def device_status(device_id: str):
    with db() as connection: row = connection.execute("SELECT timestamp FROM readings WHERE device_id=? ORDER BY timestamp DESC LIMIT 1", (device_id,)).fetchone()
    if not row: return {"device_id": device_id, "status": "no_input", "message": "No reading has been received from this device."}
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(row["timestamp"])).total_seconds()
    return {"device_id": device_id, "status": "online" if age <= 15 else "offline", "last_seen_seconds": round(age), "message": "Live data received." if age <= 15 else "No recent hardware input received; check power, Wi-Fi, and sensors."}


@app.post("/api/v1/readings", status_code=201)
async def ingest_reading(reading: ReadingIn):
    payload = reading.model_dump(mode="json")
    payload["timestamp"] = reading.timestamp.isoformat()
    generated_alerts = alerts_for(reading)
    notification_ids: list[int] = []
    recorded_alerts: list[dict] = []
    with db() as connection:
        connection.execute("""INSERT INTO readings(device_id,timestamp,heart_rate,spo2,temperature_c,ecg,fall_detected,battery_pct,systolic_bp,diastolic_bp,blood_pressure_estimated,latitude,longitude)
        VALUES(:device_id,:timestamp,:heart_rate,:spo2,:temperature_c,:ecg,:fall_detected,:battery_pct,:systolic_bp,:diastolic_bp,:blood_pressure_estimated,:latitude,:longitude)""", payload)
        for alert in generated_alerts:
            # Avoid sending a new SMS every second while one abnormal reading persists.
            duplicate = connection.execute("SELECT 1 FROM alerts WHERE device_id=? AND code=? AND timestamp >= datetime(?, '-5 minutes') LIMIT 1", (reading.device_id, alert["code"], payload["timestamp"])).fetchone()
            if duplicate:
                continue
            cursor = connection.execute("INSERT INTO alerts(device_id,timestamp,severity,code,message) VALUES(?,?,?,?,?)",
                (reading.device_id, payload["timestamp"], alert["severity"], alert["code"], alert["message"]))
            recorded_alerts.append(alert)
            patient = connection.execute("SELECT full_name,phone,family_phone,doctor_phone FROM patients WHERE device_id=?", (reading.device_id,)).fetchone()
            if patient:
                location = f"https://maps.google.com/?q={reading.latitude},{reading.longitude}" if reading.latitude is not None and reading.longitude is not None else "Location unavailable from wearable"
                recipients = (("patient", patient["phone"]), ("family", patient["family_phone"]), ("doctor", patient["doctor_phone"]))
                for role, phone in recipients:
                    # High/critical events notify the family and doctor as well as the patient.
                    if phone and (alert["severity"] in ("high", "critical") or role == "patient"):
                        queued = connection.execute("INSERT INTO notification_outbox(alert_id,recipient_role,recipient_phone,location_text,message,timestamp) VALUES(?,?,?,?,?,?)", (cursor.lastrowid, role, phone, location, f"VitalWatch {alert['severity']} alert for {patient['full_name']}: {alert['message']} {location}", payload["timestamp"]))
                        notification_ids.append(queued.lastrowid)
    for notification_id in notification_ids:
        deliver_sms(notification_id)
    message = {"type": "reading", "reading": display_reading(payload), "alerts": recorded_alerts}
    await manager.broadcast(message)
    return {"accepted": True, "alerts": recorded_alerts}


@app.get("/api/v1/devices/{device_id}/latest")
def latest(device_id: str):
    with db() as connection:
        row = connection.execute("SELECT * FROM readings WHERE device_id=? ORDER BY timestamp DESC LIMIT 1", (device_id,)).fetchone()
    if not row:
        raise HTTPException(404, "No readings for this device")
    return display_reading(dict(row))


@app.get("/api/v1/devices")
def list_devices():
    """Return each known device and its most recent reading."""
    with db() as connection:
        rows = connection.execute("""
            SELECT r.* FROM readings AS r
            INNER JOIN (
              SELECT device_id, MAX(timestamp) AS latest_timestamp
              FROM readings GROUP BY device_id
            ) AS latest ON r.device_id = latest.device_id AND r.timestamp = latest.latest_timestamp
            ORDER BY r.device_id
        """).fetchall()
    return [display_reading(dict(row)) for row in rows]


@app.get("/api/v1/devices/{device_id}/history")
def history(device_id: str, limit: int = 120):
    limit = min(max(limit, 1), 1000)
    with db() as connection:
        rows = connection.execute("SELECT * FROM readings WHERE device_id=? ORDER BY timestamp DESC LIMIT ?", (device_id, limit)).fetchall()
    return [display_reading(dict(row)) for row in reversed(rows)]


@app.get("/api/v1/devices/{device_id}/insights")
def device_insights(device_id: str):
    """Personalized, explainable intelligence derived from this device's history."""
    return build_insights(device_id)


@app.get("/api/v1/devices/{device_id}/timeline")
def device_timeline(device_id: str, limit: int = 30):
    """A compact, human-readable history rather than a stream of raw values."""
    insights = build_insights(device_id)
    with db() as connection:
        alerts = connection.execute(
            "SELECT timestamp, severity, code, message FROM alerts WHERE device_id=? ORDER BY timestamp DESC LIMIT ?",
            (device_id, min(max(limit, 1), 100)),
        ).fetchall()
    events = [{"timestamp": row["timestamp"], "kind": "alert", "severity": row["severity"], "title": row["code"].replace("_", " ").title(), "detail": row["message"]} for row in alerts]
    for factor in insights["explainability"][:4]:
        events.append({"timestamp": insights["generated_at"], "kind": "insight", "severity": factor["strength"], "title": "Personal baseline change", "detail": f"{factor['label']} is {factor['direction']} the learned baseline."})
    return sorted(events, key=lambda event: event["timestamp"], reverse=True)[:limit]


@app.get("/api/v1/alerts")
def list_alerts(limit: int = 20, device_id: str | None = None):
    with db() as connection:
        query = "SELECT * FROM alerts"
        parameters: list[object] = []
        if device_id:
            query += " WHERE device_id=?"
            parameters.append(device_id)
        query += " ORDER BY timestamp DESC LIMIT ?"
        parameters.append(min(max(limit, 1), 100))
        rows = connection.execute(query, parameters).fetchall()
    return [dict(row) for row in rows]

@app.get("/api/v1/devices/{device_id}/alert-settings")
def get_alert_settings(device_id: str):
    return display_settings(device_id)

@app.put("/api/v1/devices/{device_id}/alert-settings")
def save_alert_settings(device_id: str, settings: AlertSettingsIn):
    if settings.heart_rate_low >= settings.heart_rate_high:
        raise HTTPException(422, "The lower heart-rate limit must be below the upper limit.")
    if settings.temperature_low >= settings.temperature_high:
        raise HTTPException(422, "The lower temperature limit must be below the upper limit.")
    values = settings.model_dump()
    values["temperature_low"] = fahrenheit_to_celsius(values["temperature_low"])
    values["temperature_high"] = fahrenheit_to_celsius(values["temperature_high"])
    with db() as connection:
        connection.execute("""INSERT INTO alert_settings(device_id,heart_rate_low,heart_rate_high,spo2_low,temperature_low,temperature_high,systolic_low,systolic_high,diastolic_low,diastolic_high)
        VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(device_id) DO UPDATE SET heart_rate_low=excluded.heart_rate_low,heart_rate_high=excluded.heart_rate_high,spo2_low=excluded.spo2_low,temperature_low=excluded.temperature_low,temperature_high=excluded.temperature_high,systolic_low=excluded.systolic_low,systolic_high=excluded.systolic_high,diastolic_low=excluded.diastolic_low,diastolic_high=excluded.diastolic_high""", (device_id, *values.values()))
    return display_settings(device_id)

@app.get("/api/v1/notifications")
def notification_outbox(limit: int = 50):
    with db() as connection: rows = connection.execute("SELECT * FROM notification_outbox ORDER BY timestamp DESC LIMIT ?", (min(max(limit, 1), 100),)).fetchall()
    return [dict(row) for row in rows]


@app.patch("/api/v1/alerts/{alert_id}/acknowledge")
async def acknowledge_alert(alert_id: int):
    """Record a dashboard review; this does not resolve an alert clinically."""
    with db() as connection:
        cursor = connection.execute("UPDATE alerts SET acknowledged=1 WHERE id=?", (alert_id,))
        if cursor.rowcount == 0:
            raise HTTPException(404, "Alert not found")
        row = connection.execute("SELECT * FROM alerts WHERE id=?", (alert_id,)).fetchone()
    result = dict(row)
    await manager.broadcast({"type": "alert_acknowledged", "alert": result})
    return result


@app.websocket("/ws/live")
async def live(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


app.mount("/", StaticFiles(directory=ROOT / "frontend", html=True), name="frontend")
