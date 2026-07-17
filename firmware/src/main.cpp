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

// The bundled beat detector is sensitive to the optical signal level on some
// MAX30102 breakout boards. These values implement a small adaptive fallback
// peak detector using the same IR samples.
float irDcLevel = 0;
float irAcEnvelope = 0;
float previousIrAc = 0;
bool irSignalInitialised = false;
bool pulsePeakArmed = true;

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
  irSignalInitialised = false;
  pulsePeakArmed = true;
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
  irDcLevel += 0.01f * (static_cast<float>(ir) - irDcLevel);
  const float ac = static_cast<float>(ir) - irDcLevel;
  irAcEnvelope += 0.03f * (fabsf(ac) - irAcEnvelope);
  const float threshold = max(120.0f, irAcEnvelope * 0.55f);

  const bool risingCrossing = pulsePeakArmed && previousIrAc < threshold && ac >= threshold;
  if (ac <= threshold * 0.20f) pulsePeakArmed = true;
  previousIrAc = ac;

  if (!risingCrossing) return false;
  if (lastBeatAt != 0 && sampleAt - lastBeatAt < 300) return false;
  pulsePeakArmed = false;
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

void updateMax30102() {
  if (!max30102Ready) return;
  max30102.check();
  const unsigned long wallNow = millis();
  // FIFO reads can return several 100 Hz samples in one loop iteration.
  // millis() is identical for that whole burst, which makes all beat
  // intervals appear as zero. Keep a timestamp based on the sample rate.
  if (lastMaxSampleAt == 0 || wallNow - lastMaxSampleAt > 1000) {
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

    const bool libraryBeat = checkForBeat(ir);
    const bool adaptiveBeat = detectAdaptivePulsePeak(ir, lastMaxSampleAt);
    if (libraryBeat || adaptiveBeat) {
      const unsigned long beatSampleAt = lastMaxSampleAt;
      if (lastBeatAt > 0) {
        const float bpm = 60000.0f / static_cast<float>(beatSampleAt - lastBeatAt);
        // Discard double detections and implausible intervals, then smooth
        // the remaining beats. This makes the value stable enough to display.
        if (bpm >= 40 && bpm <= 180) recordHeartRate(bpm);
      }
      lastBeatAt = beatSampleAt;
      lastHeartRateAt = wallNow;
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

void initialiseSensors() {
  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);
  Wire.setClock(400000);
  scanI2cBus();
  dht.begin();
  analogReadResolution(12);
  analogSetPinAttenuation(ECG_PIN, ADC_11db);

  // Be explicit about both address and I2C bus. Some ESP32 boards otherwise
  // probe the default bus instead of the pins configured above.
  lastMpuAttemptAt = millis();
  mpuReady = mpu.begin(0x68, &Wire);
  Serial.println(mpuReady ? "MPU6050 ready" : "MPU6050 not found; fall readings will be unavailable.");

  max30102Ready = max30102.begin(Wire, I2C_SPEED_FAST);
  if (max30102Ready) {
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
  Serial.println("Retrying MPU6050 at 0x68...");
  mpuReady = mpu.begin(0x68, &Wire);
  if (!mpuReady) mpuReady = mpu.begin(0x69, &Wire);
  if (mpuReady) {
    mpu.setAccelerometerRange(MPU6050_RANGE_8_G);
    mpu.setGyroRange(MPU6050_RANGE_500_DEG);
    mpu.setFilterBandwidth(MPU6050_BAND_21_HZ);
    Serial.println("MPU6050 ready");
  }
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
  const int ecg = analogRead(ECG_PIN);
  reading["ecg"] = ecg;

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
  Serial.printf("AD8232 ECG raw: %d ADC\n", ecg);
  if (!max30102Ready) Serial.println("MAX30102: not detected");
  else if (lastIrReading < FINGER_IR_THRESHOLD) Serial.printf("MAX30102: place finger on sensor (IR: %lu)\n", static_cast<unsigned long>(lastIrReading));
  else {
    Serial.printf("MAX30102 IR: %lu | Heart rate: %s | SpO2 estimate: %s\n", static_cast<unsigned long>(lastIrReading),
      (!isnan(beatsPerMinute) && millis() - lastHeartRateAt < HEART_RATE_STALE_MS) ? String(beatsPerMinute, 1).c_str() : "waiting",
      !isnan(estimatedSpo2) ? String(estimatedSpo2, 1).c_str() : "waiting");
  }
  if (!mpuReady) Serial.println("MPU6050: not detected");
  else Serial.printf("MPU6050 acceleration: X %.2f, Y %.2f, Z %.2f m/s2 | Total: %.2f g | Fall: %s\n", accelX, accelY, accelZ, totalG, fallDetected ? "YES" : "no");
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
}

void setup() {
  Serial.begin(115200);
  initialiseSensors();
  connectWifi();
}

void loop() {
  if (WiFi.status() != WL_CONNECTED) connectWifi();
  updateMax30102();
  retryMpuIfNeeded();
  if (millis() - lastSentAt >= SEND_INTERVAL_MS) {
    lastSentAt = millis();
    sendReading();
  }
}
