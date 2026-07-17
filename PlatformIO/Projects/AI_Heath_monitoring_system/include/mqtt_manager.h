#ifndef MQTT_MANAGER_H
#define MQTT_MANAGER_H

#include <Arduino.h>
#include <PubSubClient.h>

#include "sensor_data.h"

void setupMQTT(PubSubClient &client);
void maintainMQTT(PubSubClient &client);
bool isMQTTConnected(PubSubClient &client);
bool publishValue(PubSubClient &client, const char *variableLabel, float value, uint64_t timestampMs);
bool publishECG(PubSubClient &client, int rawValue, float voltage, bool leadsOff, uint64_t timestampMs);
bool publishMPU6050(PubSubClient &client, const MPUData &data, uint64_t timestampMs);
bool publishMAX30102(PubSubClient &client, const MAX30102Data &data, uint64_t timestampMs);
bool publishDHT22(PubSubClient &client, const DHT22Data &data, uint64_t timestampMs);

#endif
