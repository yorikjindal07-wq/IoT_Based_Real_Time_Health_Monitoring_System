#ifndef DHT22_MANAGER_H
#define DHT22_MANAGER_H

#include <Arduino.h>
#include <DHT.h>

#include "sensor_data.h"

class DHT22Manager
{
public:
    bool begin();
    void update();
    DHT22Data getData() const;
    bool isAvailable() const;

private:
    DHT dht;
    DHT22Data data = {};
    bool initialized = false;
    uint32_t lastReadMs = 0;

public:
    DHT22Manager();
};

#endif
