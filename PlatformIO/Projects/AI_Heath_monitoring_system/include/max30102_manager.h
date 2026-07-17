#ifndef MAX30102_MANAGER_H
#define MAX30102_MANAGER_H

#include <Arduino.h>
#include <MAX30105.h>

#include "sensor_data.h"

class MAX30102Manager
{
public:
    bool begin();
    void update();
    MAX30102Data getData() const;
    bool isAvailable() const;

private:
    MAX30105 sensor;
    MAX30102Data data = {};
    bool initialized = false;
    uint32_t lastReadMs = 0;
    uint32_t lastBeginAttemptMs = 0;
    uint32_t lastTemperatureMs = 0;
    uint32_t lastBeatMs = 0;

    static const uint8_t rateBufferSize = 8;
    float rateBuffer[rateBufferSize] = {};
    uint8_t rateIndex = 0;
    uint8_t validRateCount = 0;

    static const uint8_t spo2BufferSize = 32;
    uint32_t redBuffer[spo2BufferSize] = {};
    uint32_t irBuffer[spo2BufferSize] = {};
    uint8_t spo2Index = 0;
    uint8_t spo2Count = 0;

    void updateHeartRate(uint32_t irValue);
    void updateSpO2(uint32_t redValue, uint32_t irValue);
    void updateSignalQuality(uint32_t irValue);
};

#endif
