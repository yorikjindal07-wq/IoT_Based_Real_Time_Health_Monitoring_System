#include "dht22_manager.h"

#include <math.h>

#include "config.h"

DHT22Manager::DHT22Manager() : dht(DHT_PIN, DHT_TYPE)
{
}

bool DHT22Manager::begin()
{
    dht.begin();
    initialized = true;
    data.available = true;
    data.lastReadOk = false;

    Serial.println("DHT22 ready");
    return true;
}

void DHT22Manager::update()
{
    if (!initialized)
    {
        return;
    }

    const uint32_t now = millis();
    if (now - lastReadMs < DHT22_SAMPLE_INTERVAL_MS)
    {
        return;
    }
    lastReadMs = now;

    const float humidity = dht.readHumidity();
    const float temperature = dht.readTemperature();

    if (isnan(humidity) || isnan(temperature))
    {
        data.lastReadOk = false;
        return;
    }

    data.humidity = humidity;
    data.temperature = temperature;
    data.available = true;
    data.lastReadOk = true;
    data.sampledAtMs = now;
}

DHT22Data DHT22Manager::getData() const
{
    return data;
}

bool DHT22Manager::isAvailable() const
{
    return initialized && data.lastReadOk;
}
