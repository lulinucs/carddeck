#pragma once

#include <cstdint>
#include "comms/transport.h"

namespace carddeck {

enum class AppMode : uint8_t {
    Media = 0,
    Mixer = 1,
    Macros = 2,
    System = 3,
    Hermes = 4,
    Count = 5,
};

enum class DisplayPowerState : uint8_t {
    Active = 0,
    Dimmed = 1,
    Asleep = 2,
};

enum class MediaPadId : uint8_t {
    None = 0,
    VolDown,
    VolUp,
    Prev,
    PlayPause,
    Next,
    Mute,
};

inline const char* appModeName(AppMode mode) {
    switch (mode) {
        case AppMode::Media:  return "MEDIA";
        case AppMode::Mixer:  return "MIXER";
        case AppMode::Macros: return "MACROS";
        case AppMode::System: return "SYSTEM";
        case AppMode::Hermes: return "HERMES";
        default:              return "UNKNOWN";
    }
}

inline const char* appModeTabLabel(AppMode mode) {
    switch (mode) {
        case AppMode::Media:  return "1:MED";
        case AppMode::Mixer:  return "2:MIX";
        case AppMode::Macros: return "3:MAC";
        case AppMode::System: return "4:SYS";
        case AppMode::Hermes: return "5:HRM";
        default:              return "?:---";
    }
}

struct MediaDeckState {
    MediaCommand lastCommand = MediaCommand::None;
    bool lastCommandOk = true;
    uint32_t lastCommandMs = 0;
    uint32_t txCount = 0;

    MediaPadId activePad = MediaPadId::None;
    uint32_t padFlashUntilMs = 0;

    uint8_t meterPeak = 0;       // 0..18 segments for transient activity meter
    bool meterAmber = false;
    uint32_t meterTriggerMs = 0;
};

struct DeviceStatus {
    const char* boardName = "Unknown";
    int8_t batteryPercent = -1;
    int16_t batteryMv = 0;
    bool usbMounted = false;
    bool cdcConnected = false;
    BleConnectionState bleState = BleConnectionState::Off;
    uint8_t bleBondCount = 0;
    bool companionConnected = false;  // Phase 3
    uint8_t brightness = 180;
    DisplayPowerState powerState = DisplayPowerState::Active;
    uint32_t uptimeSec = 0;
};

struct AppState {
    AppMode mode = AppMode::Media;
    TransportType activeTransport = TransportType::UsbHid;

    bool fnHeld = false;
    uint32_t lastInputMs = 0;
    uint32_t unpairConfirmUntilMs = 0;

    char toastText[32] = {0};
    bool toastAmber = false;
    uint32_t toastUntilMs = 0;

    MediaDeckState media;
    DeviceStatus device;

    bool dirty = true;
};

}  // namespace carddeck
