# VitalWatch

VitalWatch is a local-first starter system for an ESP32 health wearable. It provides a live dashboard, a FastAPI ingestion API, rule-based safety alerts, and reproducible ML training packages. It is an **educational monitoring tool, not a medical device**: its scores and alerts must not be used for diagnosis or emergency dispatch.

## Included now

- Live browser dashboard with heart rate, SpO2, temperature, fall events and ECG trace
- Validated REST ingestion endpoint for ESP32 or simulator payloads
- SQLite storage and alert audit trail (replace with PostgreSQL before deployment)
- WebSocket live updates
- Model-training scripts for heart disease, diabetes and stroke with stratified held-out evaluation
- Dataset manifest with official sources and licensing notes; datasets are downloaded locally, never silently bundled
- ESP32 PlatformIO payload template matching the API contract
- AI Health Guardian: an explainable per-device digital twin, personal-baseline deviations, composite health/recovery scores, short-window trend outlook, wellbeing guidance, multi-signal emergency decision support, and a human-readable timeline

## Start locally

1. Install Python 3.11+ and create a virtual environment.
2. Install all project dependencies: `python -m pip install -r requirements.txt`
3. Run: `uvicorn app.main:app --app-dir backend --reload`
4. Open `http://127.0.0.1:8000`.
5. In another terminal run the simulator: `python backend/scripts/simulate_device.py`.

The device endpoint is `POST /api/v1/readings`. The full OpenAPI contract is available at `/docs`.

## AI Health Guardian

After a device has sent readings, open **AI health guardian** in the dashboard. The local intelligence layer learns a robust baseline from the device's own earlier readings (at least 12 samples per metric), then explains meaningful changes rather than applying only population-wide thresholds. Its data endpoints are `GET /api/v1/devices/{device_id}/insights` and `GET /api/v1/devices/{device_id}/timeline`.

The health score, forecast, recovery index, recommendations, and emergency signal are transparent wellbeing decision support. They are not diagnostic outputs, clinical predictions, or emergency dispatch instructions.

## Fahrenheit, alerts, and notifications

The dashboard displays temperature in Fahrenheit while the ESP32 continues to send its native Celsius value. Alert limits for temperature are also set in Fahrenheit in **Alerts centre**. High- and critical-severity events are deduplicated for five minutes, displayed as low-to-high meters, raise a browser alarm, and queue messages for the linked patient, family contact, and doctor.

To send queued messages as real SMS alerts, set these environment variables before starting the API with a Twilio account:

```text
TWILIO_ACCOUNT_SID=...
TWILIO_AUTH_TOKEN=...
TWILIO_FROM_NUMBER=+1...
```

Without these values, the system safely retains messages in the local notification queue rather than contacting an external provider. The **Health history** workspace shows stored wearable values and saved screening results. The weekly and two-week outlook is an explicitly experimental trend projection; it requires data spread over time and is not a medical prediction.

## ML datasets and honest accuracy

See [datasets/README.md](datasets/README.md) for the approved sources and [ml/README.md](ml/README.md) for the evaluation protocol. Accuracy is not pre-filled: each training run produces `ml/artifacts/<task>/metrics.json` using an untouched test split. Model selection must use clinically appropriate measures (recall, PR-AUC, calibration), not accuracy alone.

## Safety and production checklist

Before using with real people, add authenticated device identities, TLS, PostgreSQL/TimescaleDB, encrypted secrets, consent management, clinical validation, security testing, alert delivery integration, on-call procedures, and applicable regulatory approval. Threshold alerts in this starter are demonstrations only.
