#include "max30102_manager.h"

#include <Wire.h>
#include <heartRate.h>
#include <math.h>

#include "config.h"

static bool isI2CDevicePresent(uint8_t address)
{
    Wire.beginTransmission(address);
    return Wire.endTransmission() == 0;
}

static float clampFloat(float value, float minimum, float maximum)
{
    if (value < minimum)
    {
        return minimum;
    }
    if (value > maximum)
    {
        return maximum;
    }
    return value;
}

bool MAX30102Manager::begin()
{
    lastBeginAttemptMs = millis();

    Wire.begin(MPU6050_SDA_PIN, MPU6050_SCL_PIN);
    Wire.setClock(I2C_FREQUENCY_HZ);

    if (!isI2CDevicePresent(MAX30102_ADDRESS))
    {
        data.available = false;
        Serial.println("MAX30102 not detected at 0x57. Check VIN/VCC, GND, SDA, and SCL wiring.");
        return false;
    }

    initialized = sensor.begin(Wire, I2C_SPEED_FAST);
    data.available = initialized;

    if (!initialized)
    {
        Serial.println("MAX30102 detected on I2C, but the driver could not start it.");
        return false;
    }

    sensor.setup(
        MAX30102_LED_BRIGHTNESS,
        MAX30102_SAMPLE_AVERAGE,
        MAX30102_LED_MODE,
        MAX30102_SAMPLE_RATE,
        MAX30102_PULSE_WIDTH,
        MAX30102_ADC_RANGE);

    sensor.setPulseAmplitudeRed(MAX30102_LED_BRIGHTNESS);
    sensor.setPulseAmplitudeIR(MAX30102_LED_BRIGHTNESS);
    sensor.setPulseAmplitudeGreen(0);
    sensor.clearFIFO();

    data.temperature = sensor.readTemperature();

    Serial.println("MAX30102 ready");
    return true;
}

void MAX30102Manager::update()
{
    if (!initialized)
    {
        const uint32_t now = millis();
        if (now - lastBeginAttemptMs >= I2C_SENSOR_RETRY_INTERVAL_MS)
        {
            Serial.println("Retrying MAX30102");
            begin();
        }
        return;
    }

    const uint32_t now = millis();
    if (now - lastReadMs < MAX30102_SAMPLE_INTERVAL_MS)
    {
        return;
    }
    lastReadMs = now;

    sensor.check();
    while (sensor.available())
    {
        data.red = sensor.getRed();
        data.ir = sensor.getIR();
        data.sampledAtMs = millis();
        data.available = true;
        data.fingerDetected = data.ir >= MAX30102_FINGER_IR_THRESHOLD;

        if (data.fingerDetected)
        {
            updateHeartRate(data.ir);
            updateSpO2(data.red, data.ir);
            updateSignalQuality(data.ir);
        }
        else
        {
            data.heartRate = 0.0f;
            data.spo2 = 0.0f;
            data.signalQuality = 0.0f;
            data.beatDetected = false;
            validRateCount = 0;
            rateIndex = 0;
            spo2Count = 0;
            spo2Index = 0;
            lastBeatMs = 0;
        }

        sensor.nextSample();
    }

    if (now - lastTemperatureMs >= MAX30102_TEMP_INTERVAL_MS)
    {
        lastTemperatureMs = now;
        data.temperature = sensor.readTemperature();
    }
}

MAX30102Data MAX30102Manager::getData() const
{
    return data;
}

bool MAX30102Manager::isAvailable() const
{
    return initialized;
}

void MAX30102Manager::updateHeartRate(uint32_t irValue)
{
    data.beatDetected = false;

    if (!checkForBeat(irValue))
    {
        return;
    }

    const uint32_t now = millis();
    data.beatDetected = true;

    if (lastBeatMs == 0)
    {
        lastBeatMs = now;
        return;
    }

    const uint32_t deltaMs = now - lastBeatMs;
    lastBeatMs = now;

    if (deltaMs < 300 || deltaMs > 2000)
    {
        return;
    }

    const float bpm = 60000.0f / static_cast<float>(deltaMs);
    if (bpm < 40.0f || bpm > 180.0f)
    {
        return;
    }

    rateBuffer[rateIndex] = bpm;
    rateIndex = (rateIndex + 1) % rateBufferSize;
    if (validRateCount < rateBufferSize)
    {
        validRateCount++;
    }

    float total = 0.0f;
    for (uint8_t i = 0; i < validRateCount; i++)
    {
        total += rateBuffer[i];
    }
    data.heartRate = total / validRateCount;
}

void MAX30102Manager::updateSpO2(uint32_t redValue, uint32_t irValue)
{
    redBuffer[spo2Index] = redValue;
    irBuffer[spo2Index] = irValue;
    spo2Index = (spo2Index + 1) % spo2BufferSize;
    if (spo2Count < spo2BufferSize)
    {
        spo2Count++;
    }

    if (spo2Count < spo2BufferSize)
    {
        return;
    }

    float redMean = 0.0f;
    float irMean = 0.0f;
    for (uint8_t i = 0; i < spo2BufferSize; i++)
    {
        redMean += redBuffer[i];
        irMean += irBuffer[i];
    }
    redMean /= spo2BufferSize;
    irMean /= spo2BufferSize;

    if (redMean <= 0.0f || irMean <= 0.0f)
    {
        return;
    }

    float redAC = 0.0f;
    float irAC = 0.0f;
    for (uint8_t i = 0; i < spo2BufferSize; i++)
    {
        const float redDiff = static_cast<float>(redBuffer[i]) - redMean;
        const float irDiff = static_cast<float>(irBuffer[i]) - irMean;
        redAC += redDiff * redDiff;
        irAC += irDiff * irDiff;
    }

    redAC = sqrtf(redAC / spo2BufferSize);
    irAC = sqrtf(irAC / spo2BufferSize);

    if (irAC <= 0.0f)
    {
        return;
    }

    const float ratio = (redAC / redMean) / (irAC / irMean);
    data.spo2 = clampFloat(110.0f - (25.0f * ratio), 70.0f, 100.0f);
}

void MAX30102Manager::updateSignalQuality(uint32_t irValue)
{
    data.signalQuality = clampFloat(
        (static_cast<float>(irValue) - MAX30102_FINGER_IR_THRESHOLD) / 100000.0f,
        0.0f,
        1.0f);
}
