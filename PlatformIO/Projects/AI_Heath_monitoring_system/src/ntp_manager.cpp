#include "ntp_manager.h"

#include <time.h>

#include "config.h"
#include "wifi_manager.h"

static bool configured = false;
static bool synced = false;
static unsigned long lastCheckMs = 0;

void setupTimeSync()
{
    if (configured)
    {
        return;
    }

    configTime(GMT_OFFSET_SECONDS, DAYLIGHT_OFFSET_SECONDS, NTP_SERVER_1, NTP_SERVER_2);
    configured = true;
    Serial.println("NTP configured");
}

void maintainTimeSync()
{
    if (!configured)
    {
        setupTimeSync();
    }

    if (!isWiFiConnected())
    {
        return;
    }

    const unsigned long now = millis();
    if (now - lastCheckMs < 1000)
    {
        return;
    }
    lastCheckMs = now;

    struct tm timeInfo;
    const bool nowSynced = getLocalTime(&timeInfo, 10);
    if (nowSynced && !synced)
    {
        Serial.println("NTP time synchronized");
    }
    synced = nowSynced;
}

bool isTimeSynced()
{
    return synced;
}

uint64_t getEpochMillis()
{
    time_t nowSeconds = time(nullptr);

    if (nowSeconds < 1700000000)
    {
        return static_cast<uint64_t>(millis());
    }

    return (static_cast<uint64_t>(nowSeconds) * 1000ULL) + (millis() % 1000ULL);
}
