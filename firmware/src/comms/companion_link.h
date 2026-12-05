#pragma once

#include <cstddef>
#include <cstdint>
#include "comms/ble_hid.h"
#include "core/app_state.h"

namespace carddeck {

enum class CompanionChannel : uint8_t {
    None = 0,
    UsbCdc = 1,
    BleGatt = 2,
};

// Bidirectional NDJSON v1 protocol client supporting BOTH USB CDC and BLE GATT.
class CompanionLink {
public:
    static constexpr size_t kRxBufferSize = 2048;
    static constexpr uint32_t kTimeoutMs = 6000;

    void begin(const char* boardName, BleHidTransport* bleTransport = nullptr);

    // Polls USB CDC and BLE GATT non-blockingly, updates state.companion, and enforces timeout.
    bool update(AppState& state, uint32_t nowMs);

    CompanionChannel activeChannel() const { return activeChannel_; }

    void sendHello(const char* currentMode = "MEDIA");
    void sendPong();
    void sendMode(const char* modeName);
    void sendDisplayCommand(const char* cmd);
    void sendMasterVolumeDelta(int8_t delta);
    void sendMasterMuteToggle();
    void sendAppVolumeDelta(const char* appId, int8_t delta);
    void sendAppMuteToggle(const char* appId);
    void sendAppPinToggle(const char* appId);
    void sendMacroRun(const char* macroId);
    void sendRefresh();

private:
    struct LineBuffer {
        char buf[kRxBufferSize];
        size_t len = 0;
        bool overflow = false;
    };

    bool feedByte(LineBuffer& lb,
                  char ch,
                  CompanionChannel srcChannel,
                  AppState& state,
                  uint32_t nowMs);
    void writeRawLine(const uint8_t* data, size_t len);
    bool processLine(const char* line, CompanionChannel srcChannel, AppState& state, uint32_t nowMs);
    void clearStaleData(AppState& state);
    void clampMixerSelection(MixerState& mixer);

    const char* boardName_ = "M5Cardputer";
    BleHidTransport* ble_ = nullptr;
    CompanionChannel activeChannel_ = CompanionChannel::None;
    LineBuffer usbRx_;
    LineBuffer bleRx_;
};

}  // namespace carddeck
