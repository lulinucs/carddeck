#include "comms/ble_hid.h"

#include <Arduino.h>
#include <BLE2902.h>
#include <BLEDevice.h>
#include <BLEHIDDevice.h>
#include <BLESecurity.h>
#include <BLEServer.h>
#include <HIDTypes.h>
#include <esp_gap_ble_api.h>
#include <freertos/FreeRTOS.h>
#include <freertos/portmacro.h>

#include "core/config.h"

namespace carddeck {

namespace {

constexpr const char* kBleDeviceName = "CardDeck";
constexpr uint8_t kReportIdKeyboard = 0x01;
constexpr uint8_t kReportIdConsumer = 0x02;

// Nordic UART Service (NUS) UUIDs for cross-platform BLE GATT Companion link
constexpr const char* kCompanionServiceUuid = "6E400001-B5A3-F393-E0A9-E50E24DCCA9E";
constexpr const char* kCompanionRxUuid      = "6E400002-B5A3-F393-E0A9-E50E24DCCA9E";
constexpr const char* kCompanionTxUuid      = "6E400003-B5A3-F393-E0A9-E50E24DCCA9E";

constexpr size_t kBleRxRingSize = 4096;
constexpr size_t kBleTxChunkMax = 180;

// Standard HID Consumer Control usage IDs (USB HID Usage Tables 1.12, Page 0x0C)
constexpr uint16_t kUsageVolumeUp = 0x00E9;
constexpr uint16_t kUsageVolumeDown = 0x00EA;
constexpr uint16_t kUsageMute = 0x00E2;
constexpr uint16_t kUsagePlayPause = 0x00CD;
constexpr uint16_t kUsageScanNext = 0x00B5;
constexpr uint16_t kUsageScanPrev = 0x00B6;
constexpr uint16_t kUsageStop = 0x00B7;

// Composite BLE HID Report Map: Keyboard (ID 1) + Consumer Control 16-bit (ID 2)
const uint8_t kHidReportMap[] = {
    USAGE_PAGE(1),      0x01,       // Generic Desktop
    USAGE(1),           0x06,       // Keyboard
    COLLECTION(1),      0x01,       // Application
    REPORT_ID(1),       kReportIdKeyboard,
    USAGE_PAGE(1),      0x07,       // Keyboard/Keypad
    USAGE_MINIMUM(1),   0xE0,       // Left Control
    USAGE_MAXIMUM(1),   0xE7,       // Right GUI
    LOGICAL_MINIMUM(1), 0x00,
    LOGICAL_MAXIMUM(1), 0x01,
    REPORT_SIZE(1),     0x01,
    REPORT_COUNT(1),    0x08,
    HIDINPUT(1),        0x02,       // Modifiers
    REPORT_COUNT(1),    0x01,
    REPORT_SIZE(1),     0x08,
    HIDINPUT(1),        0x01,       // Reserved
    REPORT_COUNT(1),    0x05,
    REPORT_SIZE(1),     0x01,
    USAGE_PAGE(1),      0x08,       // LEDs
    USAGE_MINIMUM(1),   0x01,
    USAGE_MAXIMUM(1),   0x05,
    HIDOUTPUT(1),       0x02,
    REPORT_COUNT(1),    0x01,
    REPORT_SIZE(1),     0x03,
    HIDOUTPUT(1),       0x01,
    REPORT_COUNT(1),    0x06,
    REPORT_SIZE(1),     0x08,
    LOGICAL_MINIMUM(1), 0x00,
    LOGICAL_MAXIMUM(1), 0x65,
    USAGE_PAGE(1),      0x07,
    USAGE_MINIMUM(1),   0x00,
    USAGE_MAXIMUM(1),   0x65,
    HIDINPUT(1),        0x00,       // 6 keycodes
    END_COLLECTION(0),

    USAGE_PAGE(1),      0x0C,       // Consumer
    USAGE(1),           0x01,       // Consumer Control
    COLLECTION(1),      0x01,       // Application
    REPORT_ID(1),       kReportIdConsumer,
    LOGICAL_MINIMUM(1), 0x00,
    LOGICAL_MAXIMUM(2), 0xFF, 0x03,
    USAGE_MINIMUM(1),   0x00,
    USAGE_MAXIMUM(2),   0xFF, 0x03,
    REPORT_SIZE(1),     0x10,
    REPORT_COUNT(1),    0x01,
    HIDINPUT(1),        0x00,
    END_COLLECTION(0),
};

BLEServer* gServer = nullptr;
BLEHIDDevice* gHid = nullptr;
BLECharacteristic* gInputKeyboard = nullptr;
BLECharacteristic* gOutputKeyboard = nullptr;
BLECharacteristic* gInputConsumer = nullptr;

BLEService* gCompanionService = nullptr;
BLECharacteristic* gCompanionRx = nullptr;
BLECharacteristic* gCompanionTx = nullptr;

volatile bool gConnected = false;
volatile bool gNeedsAdvRestart = false;
volatile uint16_t gConnId = 0xFFFF;
uint32_t gDisconnectMs = 0;

// Lock-protected ring buffer for incoming BLE GATT Companion NDJSON bytes
portMUX_TYPE gRxMux = portMUX_INITIALIZER_UNLOCKED;
uint8_t gBleRxRing[kBleRxRingSize];
size_t gBleRxHead = 0;
size_t gBleRxTail = 0;

void pushBleRxBytes(const uint8_t* data, size_t len) {
    if (!data || len == 0) {
        return;
    }
    portENTER_CRITICAL(&gRxMux);
    for (size_t i = 0; i < len; ++i) {
        const size_t nextHead = (gBleRxHead + 1) % kBleRxRingSize;
        if (nextHead == gBleRxTail) {
            break;  // Drop overflow cleanly rather than corrupting head/tail
        }
        gBleRxRing[gBleRxHead] = data[i];
        gBleRxHead = nextHead;
    }
    portEXIT_CRITICAL(&gRxMux);
}

void clearBleRxRing() {
    portENTER_CRITICAL(&gRxMux);
    gBleRxHead = 0;
    gBleRxTail = 0;
    portEXIT_CRITICAL(&gRxMux);
}

void setInputNotifications(BLECharacteristic* chr, bool enabled) {
    if (!chr) {
        return;
    }
    BLE2902* desc = reinterpret_cast<BLE2902*>(chr->getDescriptorByUUID(BLEUUID(static_cast<uint16_t>(0x2902))));
    if (desc) {
        desc->setNotifications(enabled);
    }
}

class CompanionRxCallbacks : public BLECharacteristicCallbacks {
public:
    void onWrite(BLECharacteristic* chr) override {
        const std::string& val = chr->getValue();
        if (!val.empty()) {
            pushBleRxBytes(reinterpret_cast<const uint8_t*>(val.data()), val.size());
        }
    }
};

class CardDeckServerCallbacks : public BLEServerCallbacks {
public:
    void onConnect(BLEServer* server, esp_ble_gatts_cb_param_t* param) override {
        gConnected = true;
        gNeedsAdvRestart = false;
        clearBleRxRing();
        if (param) {
            gConnId = param->connect.conn_id;
            server->updateConnParams(param->connect.remote_bda, 0x06, 0x0C, 0, 400);
        }
        setInputNotifications(gInputKeyboard, true);
        setInputNotifications(gInputConsumer, true);
        setInputNotifications(gCompanionTx, true);
    }

    void onDisconnect(BLEServer* server) override {
        (void)server;
        gConnected = false;
        gConnId = 0xFFFF;
        gDisconnectMs = millis();
        clearBleRxRing();
        setInputNotifications(gInputKeyboard, false);
        setInputNotifications(gInputConsumer, false);
        setInputNotifications(gCompanionTx, false);
        gNeedsAdvRestart = true;
    }
};

class CardDeckSecurityCallbacks : public BLESecurityCallbacks {
public:
    uint32_t onPassKeyRequest() override { return 0; }
    void onPassKeyNotify(uint32_t passKey) override { (void)passKey; }
    bool onConfirmPIN(uint32_t pin) override {
        (void)pin;
        return true;
    }
    bool onSecurityRequest() override { return true; }
    void onAuthenticationComplete(esp_ble_auth_cmpl_t authCmpl) override {
        (void)authCmpl;
    }
};

CardDeckServerCallbacks gServerCallbacks;
CardDeckSecurityCallbacks gSecurityCallbacks;
CompanionRxCallbacks gCompanionRxCallbacks;

}  // namespace

void BleHidTransport::ensureInitialized() {
    if (initialized_) {
        return;
    }

    BLEDevice::init(kBleDeviceName);
    BLEDevice::setMTU(517);
    BLEDevice::setEncryptionLevel(ESP_BLE_SEC_ENCRYPT);
    BLEDevice::setSecurityCallbacks(&gSecurityCallbacks);

    gServer = BLEDevice::createServer();
    gServer->setCallbacks(&gServerCallbacks);

    // 1. Standard BLE HID Service (Consumer Control + Keyboard + Battery)
    gHid = new BLEHIDDevice(gServer);
    gInputKeyboard = gHid->inputReport(kReportIdKeyboard);
    gOutputKeyboard = gHid->outputReport(kReportIdKeyboard);
    gInputConsumer = gHid->inputReport(kReportIdConsumer);

    gHid->manufacturer()->setValue("CardDeck");
    gHid->pnp(0x02, 0xE502, 0xA111, 0x0210);
    gHid->hidInfo(0x00, 0x01);

    BLESecurity* security = new BLESecurity();
    security->setAuthenticationMode(ESP_LE_AUTH_BOND);
    security->setCapability(ESP_IO_CAP_NONE);
    security->setInitEncryptionKey(ESP_BLE_ENC_KEY_MASK | ESP_BLE_ID_KEY_MASK);
    security->setRespEncryptionKey(ESP_BLE_ENC_KEY_MASK | ESP_BLE_ID_KEY_MASK);

    gHid->reportMap(const_cast<uint8_t*>(kHidReportMap), sizeof(kHidReportMap));
    gHid->startServices();

    // 2. Encrypted BLE GATT Companion Service (NDJSON v1 — zero Wi-Fi/DNS!)
    gCompanionService = gServer->createService(kCompanionServiceUuid);
    gCompanionRx = gCompanionService->createCharacteristic(
        kCompanionRxUuid,
        BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
    gCompanionRx->setAccessPermissions(ESP_GATT_PERM_WRITE_ENCRYPTED);
    gCompanionRx->setCallbacks(&gCompanionRxCallbacks);

    gCompanionTx = gCompanionService->createCharacteristic(
        kCompanionTxUuid,
        BLECharacteristic::PROPERTY_NOTIFY);
    gCompanionTx->setAccessPermissions(ESP_GATT_PERM_READ_ENCRYPTED);
    BLE2902* txDesc = new BLE2902();
    txDesc->setAccessPermissions(ESP_GATT_PERM_READ_ENCRYPTED | ESP_GATT_PERM_WRITE_ENCRYPTED);
    gCompanionTx->addDescriptor(txDesc);
    gCompanionService->start();

    BLEAdvertising* advertising = gServer->getAdvertising();
    advertising->setAppearance(HID_KEYBOARD);
    advertising->addServiceUUID(gHid->hidService()->getUUID());
    advertising->setScanResponse(true);
    advertising->setMinPreferred(0x06);
    advertising->setMaxPreferred(0x12);

    initialized_ = true;
}

void BleHidTransport::setEnabled(bool enabled) {
    if (enabled == enabled_ && (!enabled || initialized_)) {
        return;
    }

    enabled_ = enabled;

    if (enabled_) {
        ensureInitialized();
        if (!gConnected) {
            gNeedsAdvRestart = false;
            gServer->getAdvertising()->start();
        }
    } else if (initialized_) {
        gNeedsAdvRestart = false;
        clearBleRxRing();
        if (gServer) {
            gServer->getAdvertising()->stop();
            if (gConnected && gConnId != 0xFFFF) {
                gServer->disconnect(gConnId);
            }
        }
    }
}

BleConnectionState BleHidTransport::state() const {
    if (!enabled_ || !initialized_) {
        return BleConnectionState::Off;
    }
    return gConnected ? BleConnectionState::Connected : BleConnectionState::Advertising;
}

bool BleHidTransport::isConnected() const {
    return enabled_ && initialized_ && gConnected;
}

uint8_t BleHidTransport::bondCount() const {
    if (!initialized_) {
        return 0;
    }
    const int count = esp_ble_get_bond_device_num();
    return (count > 0) ? static_cast<uint8_t>(count) : 0;
}

void BleHidTransport::update(uint32_t nowMs) {
    if (!enabled_ || !initialized_) {
        return;
    }
    if (gNeedsAdvRestart && !gConnected && (nowMs - gDisconnectMs) >= 250) {
        gNeedsAdvRestart = false;
        if (gServer) {
            gServer->getAdvertising()->start();
        }
    }
}

size_t BleHidTransport::readCompanionBytes(uint8_t* dst, size_t maxLen) {
    if (!dst || maxLen == 0) {
        return 0;
    }
    size_t count = 0;
    portENTER_CRITICAL(&gRxMux);
    while (count < maxLen && gBleRxTail != gBleRxHead) {
        dst[count++] = gBleRxRing[gBleRxTail];
        gBleRxTail = (gBleRxTail + 1) % kBleRxRingSize;
    }
    portEXIT_CRITICAL(&gRxMux);
    return count;
}

bool BleHidTransport::sendCompanionLine(const uint8_t* data, size_t len) {
    if (!isConnected() || !gCompanionTx || !data || len == 0) {
        return false;
    }
    size_t offset = 0;
    while (offset < len) {
        size_t chunk = len - offset;
        if (chunk > kBleTxChunkMax) {
            chunk = kBleTxChunkMax;
        }
        gCompanionTx->setValue(const_cast<uint8_t*>(data + offset), chunk);
        gCompanionTx->notify();
        offset += chunk;
        if (offset < len) {
            delay(8);
        }
    }
    return true;
}

bool BleHidTransport::sendMediaCommand(MediaCommand cmd) {
    if (!isConnected() || !gInputConsumer) {
        return false;
    }

    uint16_t usage = 0;
    switch (cmd) {
        case MediaCommand::VolumeUp:   usage = kUsageVolumeUp; break;
        case MediaCommand::VolumeDown: usage = kUsageVolumeDown; break;
        case MediaCommand::Mute:       usage = kUsageMute; break;
        case MediaCommand::PlayPause:  usage = kUsagePlayPause; break;
        case MediaCommand::NextTrack:  usage = kUsageScanNext; break;
        case MediaCommand::PrevTrack:  usage = kUsageScanPrev; break;
        case MediaCommand::Stop:       usage = kUsageStop; break;
        default:                       return false;
    }

    uint8_t pressReport[2] = {
        static_cast<uint8_t>(usage & 0xFF),
        static_cast<uint8_t>((usage >> 8) & 0xFF),
    };
    uint8_t releaseReport[2] = {0x00, 0x00};

    gInputConsumer->setValue(pressReport, sizeof(pressReport));
    gInputConsumer->notify();
    delay(kHidTapHoldMs);
    gInputConsumer->setValue(releaseReport, sizeof(releaseReport));
    gInputConsumer->notify();
    return true;
}

bool BleHidTransport::sendKeyCombo(uint8_t modifiers, uint8_t key) {
    if (!isConnected() || !gInputKeyboard) {
        return false;
    }

    uint8_t pressReport[8] = {modifiers, 0x00, key, 0x00, 0x00, 0x00, 0x00, 0x00};
    uint8_t releaseReport[8] = {0};

    gInputKeyboard->setValue(pressReport, sizeof(pressReport));
    gInputKeyboard->notify();
    delay(kHidTapHoldMs);
    gInputKeyboard->setValue(releaseReport, sizeof(releaseReport));
    gInputKeyboard->notify();
    return true;
}

void BleHidTransport::setBatteryLevel(int8_t percent) {
    if (!initialized_ || !gHid || percent < 0 || percent > 100) {
        return;
    }
    if (percent == lastReportedBattery_) {
        return;
    }
    lastReportedBattery_ = percent;
    gHid->setBatteryLevel(static_cast<uint8_t>(percent));
}

uint8_t BleHidTransport::clearBonds() {
    ensureInitialized();

    if (gServer) {
        gServer->getAdvertising()->stop();
        if (gConnected && gConnId != 0xFFFF) {
            gServer->disconnect(gConnId);
            delay(120);
        }
    }

    int devNum = esp_ble_get_bond_device_num();
    uint8_t removed = 0;

    if (devNum > 0) {
        esp_ble_bond_dev_t* devList =
            static_cast<esp_ble_bond_dev_t*>(malloc(sizeof(esp_ble_bond_dev_t) * devNum));
        if (devList) {
            if (esp_ble_get_bond_device_list(&devNum, devList) == ESP_OK) {
                for (int i = 0; i < devNum; ++i) {
                    if (esp_ble_remove_bond_device(devList[i].bd_addr) == ESP_OK) {
                        removed++;
                    }
                }
            }
            free(devList);
        }
    }

    if (enabled_ && gServer) {
        gNeedsAdvRestart = false;
        gServer->getAdvertising()->start();
    }
    return removed;
}

}  // namespace carddeck
