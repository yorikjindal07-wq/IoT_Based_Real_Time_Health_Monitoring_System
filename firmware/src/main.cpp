// VitalWatch ESP32 sender for MAX30102, DHT22, MPU6050, and AD8232 sensors.
#include <Arduino.h>
#include <ArduinoJson.h>
#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>
#include <DHT.h>
#include <HTTPClient.h>
#include <MAX30105.h>
#include <WiFi.h>
#include "heartRate.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "Copy firmware/include/secrets.example.h to secrets.h and add Wi-Fi/API settings."
#endif

constexpr unsigned long SEND_INTERVAL_MS = 1000;
constexpr uint8_t I2C_SDA_PIN = 21;
constexpr uint8_t I2C_SCL_PIN = 22;
constexpr uint8_t DHT_PIN = 4;
constexpr uint8_t ECG_PIN = 34;
constexpr uint32_t ECG_SAMPLE_PERIOD_US = 4000;
constexpr uint16_t ECG_ADC_SATURATION_MARGIN = 20;
constexpr float FALL_ACCELERATION_G = 2.5f;
constexpr uint32_t FINGER_IR_THRESHOLD = 50000;
constexpr uint32_t HEART_RATE_STALE_MS = 15000;
constexpr uint32_t SENSOR_RETRY_MS = 5000;
constexpr uint32_t MAX30102_SAMPLE_PERIOD_MS = 10; // 100 samples per second

DHT dht(DHT_PIN, DHT22);
Adafruit_MPU6050 mpu;
MAX30105 max30102;
bool mpuReady = false;
bool max30102Ready = false;
unsigned long lastSentAt = 0;
unsigned long lastBeatAt = 0;
unsigned long lastHeartRateAt = 0;
unsigned long lastMaxSampleAt = 0;
unsigned long lastMpuAttemptAt = 0;
float beatsPerMinute = NAN;
float estimatedSpo2 = NAN;
uint32_t lastIrReading = 0;
uint32_t nextEcgSampleAt = 0;
uint32_t ecgTotal = 0;
uint16_t ecgSampleCount = 0;
uint16_t ecgLatestRaw = 0;
uint16_t ecgMinimum = 4095;
uint16_t ecgMaximum = 0;

// This is an educational dashboard approximation, not a blood-pressure
// measurement. The project has no calibrated cuff or pulse-transit-time
// signal, so it must never be used for a health decision.
bool estimateBloodPressure(float temperatureC, float &systolic, float &diastolic) {
  if (isnan(beatsPerMinute) || millis() - lastHeartRateAt >= HEART_RATE_STALE_MS ||
      isnan(estimatedSpo2) || isnan(temperatureC)) return false;

  const float pulseEffect = beatsPerMinute - 70.0f;
  const float oxygenEffect = 98.0f - estimatedSpo2;
  systolic = constrain(118.0f + pulseEffect * 0.35f + oxygenEffect * 0.8f, 90.0f, 150.0f);
  diastolic = constrain(76.0f + pulseEffect * 0.12f + oxygenEffect * 0.3f, 55.0f, 100.0f);
  return true;
}

// The bundled beat detector is sensitive to the optical signal level on some
// MAX30102 breakout boards. These values implement a small adaptive fallback
// peak detector using the same IR samples.
float irDcLevel = 0;
float irAcEnvelope = 0;
float previousIrAc = 0;
float previousIrSlope = 0;
float lastIrAc = 0;
float lastPulseThreshold = 0;
bool irSignalInitialised = false;
bool pulsePeakArmed = true;
uint32_t pulseCandidateCount = 0;

constexpr uint8_t HEART_RATE_WINDOW_SIZE = 5;
float heartRateWindow[HEART_RATE_WINDOW_SIZE] = {};
uint8_t heartRateWindowCount = 0;
uint8_t heartRateWindowIndex = 0;

struct PulseWindow {
  uint32_t redMin = UINT32_MAX, redMax = 0, irMin = UINT32_MAX, irMax = 0;
  uint64_t redTotal = 0, irTotal = 0;
  uint16_t count = 0;
  unsigned long startedAt = 0;
} pulseWindow;

void resetPulseWindow() {
  pulseWindow = PulseWindow{};
  pulseWindow.startedAt = millis();
}

void clearPulseMeasurements() {
  lastBeatAt = 0;
  lastHeartRateAt = 0;
  lastMaxSampleAt = 0;
  beatsPerMinute = NAN;
  estimatedSpo2 = NAN;
  heartRateWindowCount = 0;
  heartRateWindowIndex = 0;
  irDcLevel = 0;
  irAcEnvelope = 0;
  previousIrAc = 0;
  previousIrSlope = 0;
  lastIrAc = 0;
  lastPulseThreshold = 0;
  irSignalInitialised = false;
  pulsePeakArmed = true;
  pulseCandidateCount = 0;
  resetPulseWindow();
}

void recordHeartRate(float bpm) {
  heartRateWindow[heartRateWindowIndex] = bpm;
  heartRateWindowIndex = (heartRateWindowIndex + 1) % HEART_RATE_WINDOW_SIZE;
  if (heartRateWindowCount < HEART_RATE_WINDOW_SIZE) heartRateWindowCount++;

  float total = 0;
  for (uint8_t index = 0; index < heartRateWindowCount; index++) total += heartRateWindow[index];
  beatsPerMinute = total / heartRateWindowCount;
}

bool detectAdaptivePulsePeak(uint32_t ir, unsigned long sampleAt) {
  if (!irSignalInitialised) {
    irDcLevel = static_cast<float>(ir);
    irSignalInitialised = true;
    return false;
  }

  // Separate the slow optical baseline from the small pulse waveform, then
  // adapt the threshold to the observed signal instead of using a fixed value.
  // Keep the baseline filter much slower than a heartbeat. The previous
  // value (0.01 at 100 Hz) attenuated a 60–100 bpm waveform so heavily that
  // a valid, stable finger signal could never cross the beat threshold.
  irDcLevel += 0.005f * (static_cast<float>(ir) - irDcLevel);
  const float ac = static_cast<float>(ir) - irDcLevel;
  irAcEnvelope += 0.03f * (fabsf(ac) - irAcEnvelope);
  // A fingertip pulse can be only a small fraction of the DC IR level.
  // Use the measured envelope but preserve sensitivity for weaker signals.
  const float threshold = max(30.0f, irAcEnvelope * 0.08f);
  const float slope = ac - previousIrAc;

  // Detect the top of a pulse wave instead of a single threshold crossing.
  // This is more tolerant of slow, low-amplitude waves from MAX30102 boards.
  const bool pulsePeak = pulsePeakArmed && previousIrSlope > 0 && slope <= 0 && previousIrAc >= threshold;
  if (ac <= threshold * 0.20f) pulsePeakArmed = true;
  previousIrSlope = slope;
  previousIrAc = ac;
  lastIrAc = ac;
  lastPulseThreshold = threshold;

  if (!pulsePeak) return false;
  if (lastBeatAt != 0 && sampleAt - lastBeatAt < 300) return false;
  pulsePeakArmed = false;
  pulseCandidateCount++;
  return true;
}

void scanI2cBus() {
  Serial.println("Scanning I2C bus...");
  bool foundDevice = false;
  for (uint8_t address = 1; address < 127; address++) {
    Wire.beginTransmission(address);
    if (Wire.endTransmission() == 0) {
      Serial.printf("I2C device found at 0x%02X\n", address);
      foundDevice = true;
    }
  }
  if (!foundDevice) Serial.println("No I2C devices found. Check sensor power, common ground, SDA, and SCL wiring.");
}

bool readI2cRegister(uint8_t address, uint8_t reg, uint8_t &value) {
  Wire.beginTransmission(address);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) return false;
  if (Wire.requestFrom(address, static_cast<uint8_t>(1)) != 1 || !Wire.available()) return false;
  value = Wire.read();
  return true;
}

bool configureMpu6050() {
  mpu.setAccelerometerRange(MPU6050_RANGE_8_G);
  mpu.setGyroRange(MPU6050_RANGE_500_DEG);
  mpu.setFilterBandwidth(MPU6050_BAND_21_HZ);
  Serial.println("MPU6050 ready");
  return true;
}

bool beginMpu6050() {
  constexpr uint8_t addresses[] = {0x68, 0x69};
  for (const uint8_t address : addresses) {
    Wire.beginTransmission(address);
    if (Wire.endTransmission() != 0) continue;

    if (mpu.begin(address, &Wire)) return configureMpu6050();

    uint8_t whoAmI = 0;
    if (readI2cRegister(address, 0x75, whoAmI)) {
      Serial.printf("I2C device at 0x%02X has WHO_AM_I 0x%02X; it is not compatible with the MPU6050 driver.\n", address, whoAmI);
    } else {
      Serial.printf("I2C device at 0x%02X did not return its WHO_AM_I register.\n", address);
    }
  }
  return false;
}

void updateMax30102() {
  if (!max30102Ready) return;
  max30102.check();
  const unsigned long wallNow = millis();
  // FIFO reads can return several 100 Hz samples in one loop iteration.
  // millis() is identical for that whole burst, which makes all beat
  // intervals appear as zero. Keep a timestamp based on the sample rate.
  // Use signed comparison: the sample clock may be a few milliseconds ahead
  // of millis() after draining the FIFO. Unsigned subtraction interpreted
  // that normal condition as a huge delay and repeatedly reset the clock.
  if (lastMaxSampleAt == 0 || static_cast<int32_t>(wallNow - lastMaxSampleAt) > 1000) {
    lastMaxSampleAt = wallNow;
  }
  while (max30102.available()) {
    const uint32_t red = max30102.getRed();
    const uint32_t ir = max30102.getIR();
    lastIrReading = ir;
    max30102.nextSample();
    lastMaxSampleAt += MAX30102_SAMPLE_PERIOD_MS;

    // Treat weak IR as no finger. Keeping prior values after finger removal
    // made the dashboard look live even though the optical signal was gone.
    if (ir < FINGER_IR_THRESHOLD) {
      clearPulseMeasurements();
      continue;
    }
    pulseWindow.redMin = min(pulseWindow.redMin, red); pulseWindow.redMax = max(pulseWindow.redMax, red);
    pulseWindow.irMin = min(pulseWindow.irMin, ir); pulseWindow.irMax = max(pulseWindow.irMax, ir);
    pulseWindow.redTotal += red; pulseWindow.irTotal += ir; pulseWindow.count++;

    const bool adaptiveBeat = detectAdaptivePulsePeak(ir, lastMaxSampleAt);
    if (adaptiveBeat) {
      const unsigned long beatSampleAt = lastMaxSampleAt;
      if (lastBeatAt == 0) {
        // First beat establishes the reference time; a second valid beat is
        // needed before a heart-rate value can be calculated.
        lastBeatAt = beatSampleAt;
      } else {
        const unsigned long intervalMs = beatSampleAt - lastBeatAt;
        const float bpm = 60000.0f / static_cast<float>(intervalMs);
        // Do not move the reference on a duplicate or a noise spike. The
        // earlier code reset it even for invalid intervals, which could make
        // the next valid pulse look like a falsely low rate (for example 54).
        if (bpm >= 40 && bpm <= 180) {
          recordHeartRate(bpm);
          lastBeatAt = beatSampleAt;
          lastHeartRateAt = wallNow;
        } else if (intervalMs > 1500) {
          // The wearer may have placed a finger after a long gap; restart
          // the interval rather than carrying stale timing forward.
          lastBeatAt = beatSampleAt;
        }
      }
    }
  }

  // A short red/IR ratio window produces a live SpO2 estimate. It is for
  // educational display only and must not be used for a medical decision.
  if (pulseWindow.count >= 50 && millis() - pulseWindow.startedAt >= 2000) {
    const float redDc = static_cast<float>(pulseWindow.redTotal) / pulseWindow.count;
    const float irDc = static_cast<float>(pulseWindow.irTotal) / pulseWindow.count;
    const float redAc = pulseWindow.redMax - pulseWindow.redMin;
    const float irAc = pulseWindow.irMax - pulseWindow.irMin;
    if (redDc > 0 && irDc > 0 && irAc > 0) {
      const float ratio = (redAc / redDc) / (irAc / irDc);
      estimatedSpo2 = constrain(110.0f - 25.0f * ratio, 70.0f, 100.0f);
    }
    resetPulseWindow();
  }
}

void updateEcg() {
  if (nextEcgSampleAt == 0) nextEcgSampleAt = micros();
  uint8_t samplesTaken = 0;
  while (static_cast<int32_t>(micros() - nextEcgSampleAt) >= 0 && samplesTaken < 4) {
    ecgLatestRaw = analogRead(ECG_PIN);
    ecgTotal += ecgLatestRaw;
    ecgSampleCount++;
    ecgMinimum = min(ecgMinimum, ecgLatestRaw);
    ecgMaximum = max(ecgMaximum, ecgLatestRaw);
    nextEcgSampleAt += ECG_SAMPLE_PERIOD_US;
    samplesTaken++;
  }
  if (samplesTaken == 4 && static_cast<int32_t>(micros() - nextEcgSampleAt) >= 0) nextEcgSampleAt = micros() + ECG_SAMPLE_PERIOD_US;
}

uint16_t currentEcgAverage() {
  return ecgSampleCount ? static_cast<uint16_t>(ecgTotal / ecgSampleCount) : ecgLatestRaw;
}

void resetEcgWindow() {
  ecgTotal = 0;
  ecgSampleCount = 0;
  ecgMinimum = 4095;
  ecgMaximum = 0;
}

void initialiseSensors() {
  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  Wire.setClock(400000);
  scanI2cBus();
  dht.begin();
  analogReadResolution(12);
  analogSetPinAttenuation(ECG_PIN, ADC_11db);
  nextEcgSampleAt = micros();

  // Be explicit about the configured bus and try both MPU6050 addresses.
  lastMpuAttemptAt = millis();
  mpuReady = beginMpu6050();
  if (!mpuReady) Serial.println("MPU6050 unavailable; fall readings will be unavailable.");

  max30102Ready = max30102.begin(Wire, I2C_SPEED_FAST);
  if (max30102Ready) {
    // Keep the optical DC signal in a useful range. At 0x3F it was about
    // 210k and movement dominated the tiny pulse waveform.
    max30102.setup(0x1F, 4, 2, 100, 411, 4096);
    resetPulseWindow();
    Serial.println("MAX30102 ready");
  } else {
    Serial.println("MAX30102 not found; heart-rate and SpO2 readings will be unavailable.");
  }
}

void retryMpuIfNeeded() {
  if (mpuReady || millis() - lastMpuAttemptAt < SENSOR_RETRY_MS) return;
  lastMpuAttemptAt = millis();
  Serial.println("Retrying MPU6050...");
  mpuReady = beginMpu6050();
}

void connectWifi() {
  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("Connecting to Wi-Fi");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print('.');
  }
  Serial.printf("\nWi-Fi connected. Device address: %s\n", WiFi.localIP().toString().c_str());
}

void sendReading() {
  JsonDocument reading;
  reading["device_id"] = "esp32-watch-01";
  const float temperature = dht.readTemperature();
  if (!isnan(temperature)) reading["temperature_c"] = temperature;
  if (!isnan(beatsPerMinute) && millis() - lastHeartRateAt < HEART_RATE_STALE_MS) reading["heart_rate"] = beatsPerMinute;
  if (!isnan(estimatedSpo2)) reading["spo2"] = estimatedSpo2;
  float systolicBp = NAN, diastolicBp = NAN;
  if (estimateBloodPressure(temperature, systolicBp, diastolicBp)) {
    reading["systolic_bp"] = systolicBp;
    reading["diastolic_bp"] = diastolicBp;
    reading["blood_pressure_estimated"] = true;
  }
  const uint16_t ecg = currentEcgAverage();
  const uint16_t ecgPeakToPeak = ecgSampleCount ? ecgMaximum - ecgMinimum : 0;
  const bool ecgSaturated = ecgMinimum <= ECG_ADC_SATURATION_MARGIN || ecgMaximum >= 4095 - ECG_ADC_SATURATION_MARGIN;
  // Do not store a clipped ADC value as a real ECG observation.
  if (!ecgSaturated) reading["ecg"] = ecg;

  bool fallDetected = false;
  float totalG = NAN, accelX = NAN, accelY = NAN, accelZ = NAN;
  if (mpuReady) {
    sensors_event_t acceleration, gyro, sensorTemperature;
    mpu.getEvent(&acceleration, &gyro, &sensorTemperature);
    accelX = acceleration.acceleration.x; accelY = acceleration.acceleration.y; accelZ = acceleration.acceleration.z;
    totalG = sqrt(sq(accelX) + sq(accelY) + sq(accelZ)) / 9.80665f;
    fallDetected = totalG >= FALL_ACCELERATION_G;
  }
  reading["fall_detected"] = fallDetected;

  // Human-readable report for the PlatformIO serial monitor. "Waiting" means
  // the sensor has not provided a reliable sample yet, not a zero measurement.
  Serial.println("\n========== LIVE SENSOR DATA ==========");
  Serial.printf("Wi-Fi: %s | RSSI: %d dBm\n", WiFi.isConnected() ? "connected" : "disconnected", WiFi.RSSI());
  if (isnan(temperature)) Serial.println("DHT22 temperature: waiting / sensor not detected");
  else Serial.printf("DHT22 temperature: %.1f C\n", temperature);
  Serial.printf("AD8232 ECG: average %u ADC | waveform span %u ADC (%u samples)\n", ecg, ecgPeakToPeak, ecgSampleCount);
  if (ecgSaturated) Serial.println("AD8232 ECG warning: signal is saturating. Use 3.3V power and check OUT-to-GPIO34 plus electrode wiring.");
  if (!max30102Ready) Serial.println("MAX30102: not detected");
  else if (lastIrReading < FINGER_IR_THRESHOLD) Serial.printf("MAX30102: place finger on sensor (IR: %lu)\n", static_cast<unsigned long>(lastIrReading));
  else {
    Serial.printf("MAX30102 IR: %lu | Heart rate: %s | SpO2 estimate: %s\n", static_cast<unsigned long>(lastIrReading),
      (!isnan(beatsPerMinute) && millis() - lastHeartRateAt < HEART_RATE_STALE_MS) ? String(beatsPerMinute, 1).c_str() : "waiting",
      !isnan(estimatedSpo2) ? String(estimatedSpo2, 1).c_str() : "waiting");
    Serial.printf("MAX30102 pulse signal: AC %.0f | threshold %.0f | candidates %lu\n", lastIrAc, lastPulseThreshold, static_cast<unsigned long>(pulseCandidateCount));
  }
  if (!mpuReady) Serial.println("MPU6050: not detected");
  else Serial.printf("MPU6050 acceleration: X %.2f, Y %.2f, Z %.2f m/s2 | Total: %.2f g | Fall: %s\n", accelX, accelY, accelZ, totalG, fallDetected ? "YES" : "no");
  if (isnan(systolicBp)) Serial.println("Blood pressure estimate: waiting for stable heart-rate and SpO2 data");
  else Serial.printf("Blood pressure estimate (demo only): %.0f / %.0f mmHg\n", systolicBp, diastolicBp);
  Serial.println("======================================");

  String body;
  serializeJson(reading, body);
  Serial.printf("Payload: %s\n", body.c_str());
  HTTPClient http;
  Serial.printf("Posting to %s\n", VITALWATCH_API_URL);
  http.begin(VITALWATCH_API_URL);
  http.addHeader("Content-Type", "application/json");
  const int status = http.POST(body);
  if (status > 0) {
    Serial.printf("POST /readings -> %d\n", status);
    if (status != 201) Serial.printf("Server response: %s\n", http.getString().c_str());
  } else {
    Serial.printf("POST failed (%d): %s\n", status, http.errorToString(status).c_str());
  }
  http.end();
  resetEcgWindow();
}

void setup() {
  Serial.begin(115200);
  initialiseSensors();
  connectWifi();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWifi();
  updateMax30102();
  updateEcg();
  retryMpuIfNeeded();
  if (millis() - lastSentAt >= SEND_INTERVAL_MS) {
    lastSentAt = millis();
    sendReading();
  }
}
