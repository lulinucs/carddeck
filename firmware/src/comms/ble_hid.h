#pragma once

#include <cstdint>
#include "comms/transport.h"

namespace carddeck {

// Isolated Bluetooth LE HID (HOGP) transport:
// - Consumer Control (media keys) + Keyboard (shortcuts ready)
// - Windows 10/11 secure bonding & automatic reconnect
// - Explicit enable/disable to prevent duplicate HID commands when USB is active
// - Bond listing & clearing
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

    // Removes all stored BLE bonds and restarts advertising if enabled.
    uint8_t clearBonds();

private:
    void ensureInitialized();

    bool initialized_ = false;
    bool enabled_ = false;
    int8_t lastReportedBattery_ = -1;
};

}  // namespace carddeck
