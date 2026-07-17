#include "ad8232.h"

#include "config.h"

void setupAD8232()
{
    pinMode(ECG_PIN, INPUT);
    pinMode(LO_PLUS_PIN, INPUT);
    pinMode(LO_MINUS_PIN, INPUT);

    analogReadResolution(12);
    analogSetPinAttenuation(ECG_PIN, ADC_11db);
}

ECGSample readECGSample()
{
    ECGSample sample;
    sample.raw = readECGRaw();
    sample.voltage = rawToVoltage(sample.raw);
    sample.leadsOff = areLeadsOff();
    sample.sampledAtMs = millis();
    return sample;
}

bool areLeadsOff()
{
    return digitalRead(LO_PLUS_PIN) == HIGH || digitalRead(LO_MINUS_PIN) == HIGH;
}

int readECGRaw()
{
    return analogRead(ECG_PIN);
}

float rawToVoltage(int rawValue)
{
    return (static_cast<float>(rawValue) / ADC_MAX_COUNTS) * ADC_REFERENCE_VOLTAGE;
}
