#ifndef AD8232_H
#define AD8232_H

#include <Arduino.h>

struct ECGSample
{
    int raw;
    float voltage;
    bool leadsOff;
    uint32_t sampledAtMs;
};

void setupAD8232();
ECGSample readECGSample();
bool areLeadsOff();
int readECGRaw();
float rawToVoltage(int rawValue);

#endif
