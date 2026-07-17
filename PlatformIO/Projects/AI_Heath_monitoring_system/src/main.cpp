#include <Arduino.h>
#include <PubSubClient.h>
#include <WiFi.h>

#ifdef MPU6050_SELF_TEST
#include "mpu6050_self_test.h"

void setup()
{
    setupMPU6050SelfTest();
}

void loop()
{
    loopMPU6050SelfTest();
}

#else

#include "ad8232.h"
#include "config.h"
#include "dht22_manager.h"
#include "max30102_manager.h"
#include "mpu6050_manager.h"
#include "mqtt_manager.h"
#include "ntp_manager.h"
#include "wifi_manager.h"

static WiFiClient wifiClient;
static PubSubClient mqttClient(wifiClient);
static MPU6050Manager imu;
static MAX30102Manager pulseOximeter;
static DHT22Manager environmentSensor;

static uint32_t nextECGSampleUs = 0;
static uint32_t lastSerialPrintMs = 0;
static uint32_t lastPublishMs = 0;
static ECGSample latestSample = {0, 0.0f, true, 0};
static MPUData latestMPUData = {};
static MAX30102Data latestMAXData = {};
static DHT22Data latestDHTData = {};

static uint32_t sampleCount = 0;
static uint32_t leadsOffCount = 0;
static uint32_t rawAccumulator = 0;

static void sampleECG()
{
    latestSample = readECGSample();
    sampleCount++;
    rawAccumulator += static_cast<uint32_t>(latestSample.raw);

    if (latestSample.leadsOff)
    {
        leadsOffCount++;
    }
}

static void printECGStatus()
{
    const uint32_t now = millis();
    if (now - lastSerialPrintMs < ECG_PRINT_INTERVAL_MS)
    {
        return;
    }
    lastSerialPrintMs = now;

    Serial.print("ECG raw: ");
    Serial.print(latestSample.raw);
    Serial.print(" | voltage: ");
    Serial.print(latestSample.voltage, 4);
    Serial.print(" V | leads: ");
    Serial.print(latestSample.leadsOff ? "OFF" : "ON");
    Serial.print(" | Wi-Fi: ");
    Serial.print(isWiFiConnected() ? "OK" : "NO");
    Serial.print(" | MQTT: ");
    Serial.print(isMQTTConnected(mqttClient) ? "OK" : "NO");
    Serial.print(" | time: ");
    Serial.print(isTimeSynced() ? "OK" : "NO");
    Serial.print(" | MPU6050: ");
    if (latestMPUData.available)
    {
        Serial.print("pitch ");
        Serial.print(latestMPUData.pitch, 1);
        Serial.print(" roll ");
        Serial.print(latestMPUData.roll, 1);
        Serial.print(" fall ");
        Serial.print(latestMPUData.fallDetected ? "YES" : "NO");
    }
    else
    {
        Serial.print("NO");
    }
    Serial.print(" | MAX30102: ");
    if (latestMAXData.available)
    {
        Serial.print(latestMAXData.fingerDetected ? "finger" : "no finger");
        Serial.print(" HR ");
        Serial.print(latestMAXData.heartRate, 1);
        Serial.print(" SpO2 ");
        Serial.println(latestMAXData.spo2, 1);
    }
    else
    {
        Serial.print("NO");
    }
    Serial.print(" | DHT22: ");
    if (latestDHTData.lastReadOk)
    {
        Serial.print(latestDHTData.temperature, 1);
        Serial.print(" C ");
        Serial.print(latestDHTData.humidity, 1);
        Serial.println(" %");
    }
    else
    {
        Serial.println("NO");
    }
}

static void publishECGStatus()
{
    const uint32_t now = millis();
    if (now - lastPublishMs < UBIDOTS_PUBLISH_INTERVAL_MS)
    {
        return;
    }
    lastPublishMs = now;

    if (sampleCount == 0)
    {
        return;
    }

    const int averageRaw = static_cast<int>(rawAccumulator / sampleCount);
    const float averageVoltage = rawToVoltage(averageRaw);
    const bool mostlyLeadsOff = leadsOffCount > (sampleCount / 2);

    const bool published = publishECG(
        mqttClient,
        averageRaw,
        averageVoltage,
        mostlyLeadsOff,
        getEpochMillis());

    const bool mpuPublished = publishMPU6050(mqttClient, latestMPUData, getEpochMillis());
    const bool maxPublished = publishMAX30102(mqttClient, latestMAXData, getEpochMillis());
    const bool dhtPublished = publishDHT22(mqttClient, latestDHTData, getEpochMillis());

    Serial.print("Ubidots ECG publish: ");
    Serial.print(published ? "OK" : "skipped");
    Serial.print(" | MPU6050 publish: ");
    Serial.print(mpuPublished ? "OK" : "skipped");
    Serial.print(" | MAX30102 publish: ");
    Serial.print(maxPublished ? "OK" : "skipped");
    Serial.print(" | DHT22 publish: ");
    Serial.println(dhtPublished ? "OK" : "skipped");

    sampleCount = 0;
    leadsOffCount = 0;
    rawAccumulator = 0;
}

void setup()
{
    Serial.begin(115200);
    delay(200);

    Serial.println();
    Serial.println("ESP32 IoT Health Monitoring System - Module 1");

    setupAD8232();
    imu.begin();
    pulseOximeter.begin();
    environmentSensor.begin();
    setupWiFi();
    setupTimeSync();
    setupMQTT(mqttClient);

    nextECGSampleUs = micros();
}

void loop()
{
    maintainWiFi();
    maintainTimeSync();
    maintainMQTT(mqttClient);
    imu.update();
    latestMPUData = imu.getData();
    pulseOximeter.update();
    latestMAXData = pulseOximeter.getData();
    environmentSensor.update();
    latestDHTData = environmentSensor.getData();

    const uint32_t nowUs = micros();
    if (static_cast<int32_t>(nowUs - nextECGSampleUs) >= 0)
    {
        nextECGSampleUs += ECG_SAMPLE_INTERVAL_US;
        sampleECG();
    }

    printECGStatus();
    publishECGStatus();
}

#endif
