#ifndef WIFI_MANAGER_H
#define WIFI_MANAGER_H

#include <Arduino.h>

void setupWiFi();
void maintainWiFi();
bool isWiFiConnected();
String getWiFiStatusText();

#endif
