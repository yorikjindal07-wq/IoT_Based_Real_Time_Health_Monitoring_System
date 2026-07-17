#include "mpu6050_manager.h"

#include <Wire.h>
#include <math.h>

#include "config.h"

static bool isI2CDevicePresent(uint8_t address)
{
    Wire.beginTransmission(address);
    return Wire.endTransmission() == 0;
}

static void printI2CScan()
{
    Serial.print("I2C scan on SDA ");
    Serial.print(MPU6050_SDA_PIN);
    Serial.print(", SCL ");
    Serial.print(MPU6050_SCL_PIN);
    Serial.print(":");

    bool foundAny = false;
    for (uint8_t address = 1; address < 127; address++)
    {
        if (isI2CDevicePresent(address))
        {
            foundAny = true;
            Serial.print(" 0x");
            if (address < 16)
            {
                Serial.print("0");
            }
            Serial.print(address, HEX);
        }
    }

    if (!foundAny)
    {
        Serial.print(" no devices found");
    }
    Serial.println();
}

static bool beginMPUAtAddress(Adafruit_MPU6050 &mpu, uint8_t address)
{
    if (!isI2CDevicePresent(address))
    {
        return false;
    }

    return mpu.begin(address, &Wire);
}

bool MPU6050Manager::begin()
{
    lastBeginAttemptMs = millis();

    Wire.begin(MPU6050_SDA_PIN, MPU6050_SCL_PIN);
    Wire.setClock(I2C_FREQUENCY_HZ);
    printI2CScan();

    initialized = beginMPUAtAddress(mpu, MPU6050_ADDRESS_PRIMARY);
    if (!initialized)
    {
        initialized = beginMPUAtAddress(mpu, MPU6050_ADDRESS_SECONDARY);
    }

    data.available = initialized;

    if (!initialized)
    {
        Serial.println("MPU6050 not detected. Expected address 0x68 or 0x69.");
        Serial.println("Check: VCC to 3.3V, GND to GND, SDA to GPIO21, SCL to GPIO22.");
        Serial.println("If your module has AD0, connect AD0 to GND for 0x68 or VCC for 0x69.");
        return false;
    }

    mpu.setAccelerometerRange(MPU6050_RANGE_8_G);
    mpu.setGyroRange(MPU6050_RANGE_500_DEG);
    mpu.setFilterBandwidth(MPU6050_BAND_21_HZ);

    Serial.println("MPU6050 ready");
    update();
    return true;
}

void MPU6050Manager::update()
{
    if (!initialized)
    {
        const uint32_t now = millis();
        if (now - lastBeginAttemptMs >= I2C_SENSOR_RETRY_INTERVAL_MS)
        {
            Serial.println("Retrying MPU6050");
            begin();
        }
        return;
    }

    const uint32_t now = millis();
    if (now - lastReadMs < MPU6050_SAMPLE_INTERVAL_MS)
    {
        return;
    }
    lastReadMs = now;

    sensors_event_t accel;
    sensors_event_t gyro;
    sensors_event_t temp;
    mpu.getEvent(&accel, &gyro, &temp);

    data.accelX = accel.acceleration.x;
    data.accelY = accel.acceleration.y;
    data.accelZ = accel.acceleration.z;
    data.gyroX = gyro.gyro.x;
    data.gyroY = gyro.gyro.y;
    data.gyroZ = gyro.gyro.z;
    data.temperature = temp.temperature;
    data.sampledAtMs = now;
    data.available = true;

    calculateOrientation();
    detectFall();
}

MPUData MPU6050Manager::getData() const
{
    return data;
}

bool MPU6050Manager::isAvailable() const
{
    return initialized;
}

void MPU6050Manager::calculateOrientation()
{
    data.accelerationMagnitude = sqrtf(
        (data.accelX * data.accelX) +
        (data.accelY * data.accelY) +
        (data.accelZ * data.accelZ));

    data.pitch = atan2f(
                     data.accelX,
                     sqrtf((data.accelY * data.accelY) + (data.accelZ * data.accelZ))) *
                 180.0f / PI;

    data.roll = atan2f(
                    data.accelY,
                    sqrtf((data.accelX * data.accelX) + (data.accelZ * data.accelZ))) *
                180.0f / PI;
}

void MPU6050Manager::detectFall()
{
    data.fallDetected = data.accelerationMagnitude >= MPU6050_FALL_IMPACT_THRESHOLD;
}
