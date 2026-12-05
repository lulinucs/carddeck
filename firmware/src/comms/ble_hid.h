#pragma once

#include <cstddef>
#include <cstdint>
#include "comms/transport.h"

namespace carddeck {

// Isolated Bluetooth LE HID (HOGP) + Companion GATT Service (NUS) transport:
// - Consumer Control (media keys) + Keyboard (shortcuts ready) + Battery Service
// - Encrypted BLE GATT Companion UART service for 100% wireless NDJSON v1
//   (real volume, Now Playing, Mixer, Macros, System Monitor — zero Wi-Fi/DNS!)
// - Windows 10/11 & Linux BlueZ secure bonding, auto-reconnect, and bond clearing
class BleHidTransport {
public:
    void setEnabled(bool enabled);
    bool isEnabled() const { return enabled_; }
    bool isInitialized() const { return initialized_; }

    BleConnectionState state() const;
    bool isConnected() const;
    uint8_t bondCount() const;

    // Periodic housekeeping (restarts advertising cleanly after disconnect if enabled)
    void update(uint32_t nowMs);

    bool sendMediaCommand(MediaCommand cmd);
    bool sendKeyCombo(uint8_t modifiers, uint8_t key);
    void setBatteryLevel(int8_t percent);

    // Bidirectional NDJSON v1 companion stream over BLE GATT
    size_t readCompanionBytes(uint8_t* dst, size_t maxLen);
    bool sendCompanionLine(const uint8_t* data, size_t len);

    // Removes all stored BLE bonds and restarts advertising if enabled.
    uint8_t clearBonds();

private:
    void ensureInitialized();

    bool initialized_ = false;
    bool enabled_ = false;
    int8_t lastReportedBattery_ = -1;
};

}  // namespace carddeck
