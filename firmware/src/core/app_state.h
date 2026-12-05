#pragma once

#include <cstdint>
#include "comms/transport.h"

namespace carddeck {

constexpr uint8_t kMaxMixerApps = 10;
constexpr uint8_t kMaxMacroPages = 4;
constexpr uint8_t kMaxMacrosPerPage = 6;
constexpr uint8_t kMaxTopProcesses = 4;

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

    uint8_t meterPeak = 0;
    bool meterAmber = false;
    uint32_t meterTriggerMs = 0;
};

struct CompanionMediaInfo {
    char status[8] = "NONE";
    char title[32] = {0};
    char artist[28] = {0};
    char app[18] = {0};
};

struct MixerAppEntry {
    char id[32] = {0};
    char name[16] = {0};
    int8_t volume = 0;
    bool muted = false;
    bool pinned = false;
};

struct MixerState {
    int8_t masterVolume = -1;
    bool masterMuted = false;

    uint8_t appCount = 0;
    MixerAppEntry apps[kMaxMixerApps];

    uint8_t selectedChannel = 0;
    uint8_t scrollOffset = 0;
    char selectedAppId[32] = {0};
};

struct MacroItem {
    char id[24] = {0};
    char label[12] = {0};
};

struct MacroPage {
    char name[12] = {0};
    uint8_t itemCount = 0;
    MacroItem items[kMaxMacrosPerPage];
};

struct MacrosDeckState {
    uint8_t pageCount = 0;
    uint8_t currentPage = 0;
    MacroPage pages[kMaxMacroPages];

    int8_t flashSlot = -1;
    uint32_t flashUntilMs = 0;

    bool lastAckOk = true;
    char lastAckMsg[20] = {0};
    uint32_t lastAckMs = 0;
};

struct TopProcessEntry {
    char name[14] = {0};
    uint8_t cpuPct = 0;
    uint16_t memMb = 0;
};

struct SystemTelemetry {
    bool valid = false;
    int8_t cpuPct = -1;
    int8_t gpuPct = -1;
    int8_t ramPct = -1;
    float ramUsedGb = 0.0f;
    float ramTotalGb = 0.0f;
    int16_t cpuTempC = -1;
    int16_t gpuTempC = -1;
    int32_t netRxKbps = -1;
    int32_t netTxKbps = -1;
    int32_t diskFreeGb = -1;
    int8_t diskPct = -1;
    int32_t uptimeSec = -1;

    uint8_t topCount = 0;
    TopProcessEntry top[kMaxTopProcesses];

    uint8_t subpage = 0;  // 0 = OVERVIEW gauges, 1 = TOP PROCS + HW
};

struct PendingHidChord {
    bool pending = false;
    uint8_t modifiers = 0;
    uint8_t key = 0;
};

struct CompanionState {
    bool connected = false;
    uint32_t lastRxMs = 0;
    CompanionMediaInfo now;
    MixerState mixer;
    MacrosDeckState macros;
    SystemTelemetry sys;
    PendingHidChord pendingHidKey;
    char pendingDispToast[20] = {0};
    bool pendingDispAmber = false;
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
