#include "mqtt_manager.h"

#include <WiFi.h>

#include "config.h"
#include "wifi_manager.h"

static unsigned long lastReconnectAttemptMs = 0;

static void mqttCallback(char *topic, byte *payload, unsigned int length)
{
    Serial.print("MQTT message received on ");
    Serial.print(topic);
    Serial.print(": ");

    for (unsigned int i = 0; i < length; i++)
    {
        Serial.print(static_cast<char>(payload[i]));
    }
    Serial.println();
}

static bool reconnectMQTT(PubSubClient &client)
{
    if (!isWiFiConnected())
    {
        return false;
    }

    Serial.println("Connecting MQTT");

    const bool connected = client.connect(MQTT_CLIENT_NAME, UBIDOTS_TOKEN, "");
    if (connected)
    {
        Serial.println("MQTT connected");
        return true;
    }

    Serial.print("MQTT failed, state: ");
    Serial.println(client.state());
    return false;
}

void setupMQTT(PubSubClient &client)
{
    client.setServer(MQTT_BROKER, MQTT_PORT);
    client.setCallback(mqttCallback);
    client.setSocketTimeout(MQTT_SOCKET_TIMEOUT_SECONDS);
    client.setKeepAlive(30);
}

void maintainMQTT(PubSubClient &client)
{
    if (!isWiFiConnected())
    {
        return;
    }

    if (client.connected())
    {
        client.loop();
        return;
    }

    const unsigned long now = millis();
    if (now - lastReconnectAttemptMs >= MQTT_RECONNECT_INTERVAL_MS)
    {
        lastReconnectAttemptMs = now;
        reconnectMQTT(client);
    }
}

bool isMQTTConnected(PubSubClient &client)
{
    return client.connected();
}

bool publishValue(PubSubClient &client, const char *variableLabel, float value, uint64_t timestampMs)
{
    if (!client.connected())
    {
        return false;
    }

    char topic[96];
    char payload[160];

    snprintf(topic, sizeof(topic), "/v1.6/devices/%s", DEVICE_LABEL);
    snprintf(
        payload,
        sizeof(payload),
        "{\"%s\":{\"value\":%.3f,\"timestamp\":%llu}}",
        variableLabel,
        value,
        static_cast<unsigned long long>(timestampMs));

    return client.publish(topic, payload);
}

bool publishECG(PubSubClient &client, int rawValue, float voltage, bool leadsOff, uint64_t timestampMs)
{
    if (!client.connected())
    {
        return false;
    }

    char topic[96];
    char payload[256];

    snprintf(topic, sizeof(topic), "/v1.6/devices/%s", DEVICE_LABEL);
    snprintf(
        payload,
        sizeof(payload),
        "{\"%s\":{\"value\":%d,\"timestamp\":%llu,\"context\":{\"voltage\":%.4f}},\"%s\":{\"value\":%d,\"timestamp\":%llu}}",
        ECG_VARIABLE_LABEL,
        rawValue,
        static_cast<unsigned long long>(timestampMs),
        voltage,
        LEADS_OFF_VARIABLE_LABEL,
        leadsOff ? 1 : 0,
        static_cast<unsigned long long>(timestampMs));

    return client.publish(topic, payload);
}

bool publishMPU6050(PubSubClient &client, const MPUData &data, uint64_t timestampMs)
{
    if (!client.connected() || !data.available)
    {
        return false;
    }

    char topic[96];
    char payload[768];

    snprintf(topic, sizeof(topic), "/v1.6/devices/%s", DEVICE_LABEL);
    snprintf(
        payload,
        sizeof(payload),
        "{\"accel_x\":{\"value\":%.3f,\"timestamp\":%llu},\"accel_y\":{\"value\":%.3f,\"timestamp\":%llu},\"accel_z\":{\"value\":%.3f,\"timestamp\":%llu},\"gyro_x\":{\"value\":%.3f,\"timestamp\":%llu},\"gyro_y\":{\"value\":%.3f,\"timestamp\":%llu},\"gyro_z\":{\"value\":%.3f,\"timestamp\":%llu},\"mpu_temperature\":{\"value\":%.2f,\"timestamp\":%llu},\"pitch\":{\"value\":%.2f,\"timestamp\":%llu},\"roll\":{\"value\":%.2f,\"timestamp\":%llu},\"accel_magnitude\":{\"value\":%.3f,\"timestamp\":%llu},\"fall_detected\":{\"value\":%d,\"timestamp\":%llu}}",
        data.accelX,
        static_cast<unsigned long long>(timestampMs),
        data.accelY,
        static_cast<unsigned long long>(timestampMs),
        data.accelZ,
        static_cast<unsigned long long>(timestampMs),
        data.gyroX,
        static_cast<unsigned long long>(timestampMs),
        data.gyroY,
        static_cast<unsigned long long>(timestampMs),
        data.gyroZ,
        static_cast<unsigned long long>(timestampMs),
        data.temperature,
        static_cast<unsigned long long>(timestampMs),
        data.pitch,
        static_cast<unsigned long long>(timestampMs),
        data.roll,
        static_cast<unsigned long long>(timestampMs),
        data.accelerationMagnitude,
        static_cast<unsigned long long>(timestampMs),
        data.fallDetected ? 1 : 0,
        static_cast<unsigned long long>(timestampMs));

    return client.publish(topic, payload);
}

bool publishMAX30102(PubSubClient &client, const MAX30102Data &data, uint64_t timestampMs)
{
    if (!client.connected() || !data.available)
    {
        return false;
    }

    char topic[96];
    char payload[768];

    snprintf(topic, sizeof(topic), "/v1.6/devices/%s", DEVICE_LABEL);
    snprintf(
        payload,
        sizeof(payload),
        "{\"heart_rate\":{\"value\":%.1f,\"timestamp\":%llu},\"spo2\":{\"value\":%.1f,\"timestamp\":%llu},\"finger_detected\":{\"value\":%d,\"timestamp\":%llu},\"max30102_temperature\":{\"value\":%.2f,\"timestamp\":%llu},\"ppg_ir\":{\"value\":%lu,\"timestamp\":%llu},\"ppg_red\":{\"value\":%lu,\"timestamp\":%llu},\"ppg_signal_quality\":{\"value\":%.3f,\"timestamp\":%llu}}",
        data.heartRate,
        static_cast<unsigned long long>(timestampMs),
        data.spo2,
        static_cast<unsigned long long>(timestampMs),
        data.fingerDetected ? 1 : 0,
        static_cast<unsigned long long>(timestampMs),
        data.temperature,
        static_cast<unsigned long long>(timestampMs),
        static_cast<unsigned long>(data.ir),
        static_cast<unsigned long long>(timestampMs),
        static_cast<unsigned long>(data.red),
        static_cast<unsigned long long>(timestampMs),
        data.signalQuality,
        static_cast<unsigned long long>(timestampMs));

    return client.publish(topic, payload);
}

bool publishDHT22(PubSubClient &client, const DHT22Data &data, uint64_t timestampMs)
{
    if (!client.connected() || !data.available || !data.lastReadOk)
    {
        return false;
    }

    char topic[96];
    char payload[256];

    snprintf(topic, sizeof(topic), "/v1.6/devices/%s", DEVICE_LABEL);
    snprintf(
        payload,
        sizeof(payload),
        "{\"body_temperature\":{\"value\":%.2f,\"timestamp\":%llu},\"humidity\":{\"value\":%.2f,\"timestamp\":%llu}}",
        data.temperature,
        static_cast<unsigned long long>(timestampMs),
        data.humidity,
        static_cast<unsigned long long>(timestampMs));

    return client.publish(topic, payload);
}
