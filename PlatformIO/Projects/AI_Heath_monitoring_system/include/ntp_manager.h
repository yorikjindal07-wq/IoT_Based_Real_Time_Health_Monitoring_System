#ifndef NTP_MANAGER_H
#define NTP_MANAGER_H

#include <Arduino.h>

void setupTimeSync();
void maintainTimeSync();
bool isTimeSynced();
uint64_t getEpochMillis();

#endif
