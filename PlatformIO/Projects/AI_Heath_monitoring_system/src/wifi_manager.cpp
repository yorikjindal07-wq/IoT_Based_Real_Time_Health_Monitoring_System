#include "wifi_manager.h"

#include <WiFi.h>

#include "config.h"

static unsigned long lastReconnectAttemptMs = 0;
static wl_status_t lastStatus = WL_IDLE_STATUS;

static void beginWiFi()
{
    WiFi.disconnect(false);
    WiFi.mode(WIFI_STA);
    WiFi.setSleep(false);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

void setupWiFi()
{
    Serial.println();
    Serial.println("Starting Wi-Fi");
    beginWiFi();
    lastReconnectAttemptMs = millis();
}

void maintainWiFi()
{
    const wl_status_t status = WiFi.status();

    if (status != lastStatus)
    {
        lastStatus = status;
        Serial.print("Wi-Fi status: ");
        Serial.println(getWiFiStatusText());

        if (status == WL_CONNECTED)
        {
            Serial.print("IP address: ");
            Serial.println(WiFi.localIP());
        }
    }

    if (status == WL_CONNECTED)
    {
        return;
    }

    const unsigned long now = millis();
    if (now - lastReconnectAttemptMs >= WIFI_RECONNECT_INTERVAL_MS)
    {
        lastReconnectAttemptMs = now;
        Serial.println("Reconnecting Wi-Fi");
        beginWiFi();
    }
}

bool isWiFiConnected()
{
    return WiFi.status() == WL_CONNECTED;
}

String getWiFiStatusText()
{
    switch (WiFi.status())
    {
    case WL_IDLE_STATUS:
        return "idle";
    case WL_NO_SSID_AVAIL:
        return "SSID not available";
    case WL_SCAN_COMPLETED:
        return "scan completed";
    case WL_CONNECTED:
        return "connected";
    case WL_CONNECT_FAILED:
        return "connection failed";
    case WL_CONNECTION_LOST:
        return "connection lost";
    case WL_DISCONNECTED:
        return "disconnected";
    default:
        return "unknown";
    }
}
