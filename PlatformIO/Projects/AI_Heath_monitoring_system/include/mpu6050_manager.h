#ifndef MPU6050_MANAGER_H
#define MPU6050_MANAGER_H

#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>
#include <Arduino.h>

#include "sensor_data.h"

class MPU6050Manager
{
public:
    bool begin();
    void update();
    MPUData getData() const;
    bool isAvailable() const;

private:
    Adafruit_MPU6050 mpu;
    MPUData data = {};
    bool initialized = false;
    uint32_t lastReadMs = 0;
    uint32_t lastBeginAttemptMs = 0;

    void calculateOrientation();
    void detectFall();
};

#endif
