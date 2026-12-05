#pragma once

#include <cstdint>
#include "comms/transport.h"

namespace carddeck {

constexpr uint8_t kMaxMixerApps = 10;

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

    uint8_t meterPeak = 0;       // 0..18 segments for HID-only transient activity
    bool meterAmber = false;
    uint32_t meterTriggerMs = 0;
};

struct CompanionMediaInfo {
    char status[8] = "NONE";     // "PLAY", "PAUSE", "STOP", "NONE"
    char title[32] = {0};
    char artist[28] = {0};
    char app[18] = {0};
};

struct MixerAppEntry {
    char id[32] = {0};
    char name[16] = {0};
    int8_t volume = 0;           // 0..100
    bool muted = false;
    bool pinned = false;
};

struct MixerState {
    int8_t masterVolume = -1;    // -1 = unavailable, 0..100 = real Windows %
    bool masterMuted = false;

    uint8_t appCount = 0;
    MixerAppEntry apps[kMaxMixerApps];

    // Channel 0 = MASTER, Channels 1..appCount = apps[index - 1]
    uint8_t selectedChannel = 0;
    uint8_t scrollOffset = 0;
    char selectedAppId[32] = {0};
};

struct CompanionState {
    bool connected = false;
    uint32_t lastRxMs = 0;
    CompanionMediaInfo now;
    MixerState mixer;
};

struct DeviceStatus {
    const char* boardName = "Unknown";
    int8_t batteryPercent = -1;
    int16_t batteryMv = 0;
    bool usbMounted = false;
    bool cdcConnected = false;
    BleConnectionState bleState = BleConnectionState::Off;
    uint8_t bleBondCount = 0;
    bool companionConnected = false;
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
    CompanionState companion;
    DeviceStatus device;

    bool dirty = true;
};

}  // namespace carddeck
