#pragma once

#include <cstdint>

namespace carddeck {

enum class TransportType : uint8_t {
    UsbHid = 0,
    BleHid = 1,
};

enum class BleConnectionState : uint8_t {
    Off = 0,
    Advertising = 1,
    Connected = 2,
};

enum class MediaCommand : uint8_t {
    None = 0,
    VolumeUp,
    VolumeDown,
    Mute,
    PlayPause,
    NextTrack,
    PrevTrack,
    Stop,
};

inline const char* transportName(TransportType t) {
    return (t == TransportType::BleHid) ? "BLE" : "USB";
}

inline const char* bleStateLabel(BleConnectionState s) {
    switch (s) {
        case BleConnectionState::Connected:   return "CONN";
        case BleConnectionState::Advertising: return "PAIR";
        default:                              return "OFF";
    }
}

inline const char* mediaCommandShortLabel(MediaCommand cmd) {
    switch (cmd) {
        case MediaCommand::VolumeUp:   return "VOL +";
        case MediaCommand::VolumeDown: return "VOL -";
        case MediaCommand::Mute:       return "MUTE";
        case MediaCommand::PlayPause:  return "PLAY";
        case MediaCommand::NextTrack:  return "NEXT";
        case MediaCommand::PrevTrack:  return "PREV";
        case MediaCommand::Stop:       return "STOP";
        default:                       return "IDLE";
    }
}

inline const char* mediaCommandLongLabel(MediaCommand cmd) {
    switch (cmd) {
        case MediaCommand::VolumeUp:   return "VOLUME UP";
        case MediaCommand::VolumeDown: return "VOLUME DOWN";
        case MediaCommand::Mute:       return "MUTE TOGGLE";
        case MediaCommand::PlayPause:  return "PLAY / PAUSE";
        case MediaCommand::NextTrack:  return "NEXT TRACK";
        case MediaCommand::PrevTrack:  return "PREV TRACK";
        case MediaCommand::Stop:       return "STOP";
        default:                       return "READY";
    }
}

}  // namespace carddeck
