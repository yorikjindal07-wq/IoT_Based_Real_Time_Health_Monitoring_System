#include "mpu6050_self_test.h"

#include <Adafruit_MPU6050.h>
#include <Adafruit_Sensor.h>
#include <Arduino.h>
#include <Wire.h>

#include "config.h"

static Adafruit_MPU6050 mpu;
static bool mpuReady = false;
static uint8_t detectedAddress = 0;
static uint32_t lastPrintMs = 0;

static bool isI2CDevicePresent(uint8_t address)
{
    Wire.beginTransmission(address);
    return Wire.endTransmission() == 0;
}

static void printPowerTestInstructions()
{
    Serial.println();
    Serial.println("TEST 1 / TEST 2: Power check");
    Serial.println("Check MPU6050 VCC to GND with a multimeter.");
    Serial.println("Expected: about 3.3V. If your module has a power LED, it should glow.");
}

static void scanI2C()
{
    Serial.println();
    Serial.println("TEST 3: I2C scanner");
    Serial.print("Scanning SDA GPIO");
    Serial.print(MPU6050_SDA_PIN);
    Serial.print(", SCL GPIO");
    Serial.print(MPU6050_SCL_PIN);
    Serial.println("...");

    bool foundAny = false;
    for (uint8_t address = 1; address < 127; address++)
    {
        if (isI2CDevicePresent(address))
        {
            foundAny = true;
            Serial.print("Found device at 0x");
            if (address < 16)
            {
                Serial.print("0");
            }
            Serial.println(address, HEX);
        }
    }

    if (!foundAny)
    {
        Serial.println("No I2C devices found.");
    }
}

static bool readWhoAmI(uint8_t address, uint8_t &id)
{
    Wire.beginTransmission(address);
    Wire.write(0x75);
    if (Wire.endTransmission(false) != 0)
    {
        return false;
    }

    const uint8_t bytesRead = Wire.requestFrom(address, static_cast<uint8_t>(1));
    if (bytesRead != 1 || !Wire.available())
    {
        return false;
    }

    id = Wire.read();
    return true;
}

static void testWhoAmI()
{
    Serial.println();
    Serial.println("TEST 4: WHO_AM_I register");

    const uint8_t addresses[] = {MPU6050_ADDRESS_PRIMARY, MPU6050_ADDRESS_SECONDARY};
    for (uint8_t i = 0; i < 2; i++)
    {
        uint8_t id = 0;
        const uint8_t address = addresses[i];

        Serial.print("Checking address 0x");
        Serial.print(address, HEX);
        Serial.print(": ");

        if (readWhoAmI(address, id))
        {
            Serial.print("WHO_AM_I = 0x");
            Serial.println(id, HEX);
            detectedAddress = address;
        }
        else
        {
            Serial.println("No response");
        }
    }
}

static void startAccelerometerTest()
{
    Serial.println();
    Serial.println("TEST 5: Accelerometer and gyroscope data");

    if (detectedAddress == 0)
    {
        Serial.println("Cannot start data test because no MPU6050 address responded.");
        return;
    }

    mpuReady = mpu.begin(detectedAddress, &Wire);
    if (!mpuReady)
    {
        Serial.println("Adafruit MPU6050 driver could not start the sensor.");
        return;
    }

    mpu.setAccelerometerRange(MPU6050_RANGE_8_G);
    mpu.setGyroRange(MPU6050_RANGE_500_DEG);
    mpu.setFilterBandwidth(MPU6050_BAND_21_HZ);

    Serial.println("MPU6050 connected. Tilt the module and watch the values change.");
}

static void printLineTestInstructions()
{
    Serial.println();
    Serial.println("TEST 6: SDA/SCL line check");
    Serial.println("With power connected, SDA and SCL should both measure near 3.3V.");
    Serial.println("If either line is near 0V, check for a short, wrong wiring, or damaged module.");
}

void setupMPU6050SelfTest()
{
    Serial.begin(115200);
    delay(500);

    Serial.println();
    Serial.println("MPU6050 Self Test");
    Serial.println("-----------------");

    Wire.begin(MPU6050_SDA_PIN, MPU6050_SCL_PIN);
    Wire.setClock(I2C_FREQUENCY_HZ);

    printPowerTestInstructions();
    scanI2C();
    testWhoAmI();
    startAccelerometerTest();
    printLineTestInstructions();
}

void loopMPU6050SelfTest()
{
    if (!mpuReady)
    {
        delay(1000);
        return;
    }

    const uint32_t now = millis();
    if (now - lastPrintMs < 500)
    {
        return;
    }
    lastPrintMs = now;

    sensors_event_t accel;
    sensors_event_t gyro;
    sensors_event_t temp;
    mpu.getEvent(&accel, &gyro, &temp);

    Serial.print("Accel X:");
    Serial.print(accel.acceleration.x, 2);
    Serial.print(" Y:");
    Serial.print(accel.acceleration.y, 2);
    Serial.print(" Z:");
    Serial.print(accel.acceleration.z, 2);
    Serial.print(" | Gyro X:");
    Serial.print(gyro.gyro.x, 2);
    Serial.print(" Y:");
    Serial.print(gyro.gyro.y, 2);
    Serial.print(" Z:");
    Serial.print(gyro.gyro.z, 2);
    Serial.print(" | Temp:");
    Serial.println(temp.temperature, 2);
}
