#ifndef SENSOR_DATA_H
#define SENSOR_DATA_H

#include <Arduino.h>

struct MPUData
{
    float accelX;
    float accelY;
    float accelZ;
    float gyroX;
    float gyroY;
    float gyroZ;
    float temperature;
    float pitch;
    float roll;
    float accelerationMagnitude;
    bool fallDetected;
    bool available;
    uint32_t sampledAtMs;
};

struct MAX30102Data
{
    uint32_t red;
    uint32_t ir;
    float heartRate;
    float spo2;
    float temperature;
    float signalQuality;
    bool fingerDetected;
    bool beatDetected;
    bool available;
    uint32_t sampledAtMs;
};

struct DHT22Data
{
    float temperature;
    float humidity;
    bool available;
    bool lastReadOk;
    uint32_t sampledAtMs;
};

#endif
