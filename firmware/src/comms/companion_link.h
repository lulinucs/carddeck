#pragma once

#include <cstddef>
#include <cstdint>
#include "core/app_state.h"

namespace carddeck {

// Bidirectional NDJSON v1 protocol client over USB CDC Serial.
class CompanionLink {
public:
    static constexpr size_t kRxBufferSize = 2048;
    static constexpr uint32_t kTimeoutMs = 6000;

    void begin(const char* boardName);

    // Polls Serial non-blockingly, updates state.companion, and enforces timeout.
    // Returns true if state changed and UI should redraw.
    bool update(AppState& state, uint32_t nowMs);

    void sendHello();
    void sendPong();
    void sendMasterVolumeDelta(int8_t delta);
    void sendMasterMuteToggle();
    void sendAppVolumeDelta(const char* appId, int8_t delta);
    void sendAppMuteToggle(const char* appId);
    void sendAppPinToggle(const char* appId);
    void sendMacroRun(const char* macroId);
    void sendRefresh();

private:
    bool processLine(const char* line, AppState& state, uint32_t nowMs);
    void clearStaleData(AppState& state);
    void clampMixerSelection(MixerState& mixer);

    const char* boardName_ = "M5Cardputer";
    char rxBuf_[kRxBufferSize];
    size_t rxLen_ = 0;
    bool rxOverflow_ = false;
};

}  // namespace carddeck
