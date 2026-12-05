#pragma once

#include <cstdint>

namespace carddeck {

enum class Action : uint8_t {
    None = 0,

    // Mode navigation
    ModeMedia,
    ModeMixer,
    ModeMacros,
    ModeSystem,
    ModeHermes,
    NextMode,
    PrevMode,

    // Media HID controls
    VolumeDown,
    VolumeUp,
    PrevTrack,
    NextTrack,
    PlayPause,
    Mute,

    // Generic navigation / UI
    Back,
    Confirm,
    NavUp,
    NavDown,
    TogglePin,
    Refresh,

    // Macros deck extra triggers & page cycling
    MacroSlotE,
    MacroSlotS,
    PagePrev,
    PageNext,

    // Device utilities (Fn layer)
    BrightnessDown,
    BrightnessUp,
    ToggleTransport,
    ClearBleBonds,

    // Remote Display controls (Fn layer)
    DispToggleMode,
    DispOverview,
    DispToggleBlackout,
    DispToggleInfo,
    DispRefresh,
};

inline bool isActionRepeatable(Action action) {
    switch (action) {
        case Action::VolumeDown:
        case Action::VolumeUp:
        case Action::BrightnessDown:
        case Action::BrightnessUp:
        case Action::NavUp:
        case Action::NavDown:
            return true;
        default:
            return false;
    }
}

// Physical key lookup by primary ASCII / Cardputer key code + Fn modifier.
// Centralizing this table makes key remapping straightforward without touching
// the matrix scanner or UI logic.
inline Action mapKeyToAction(uint8_t baseKeyCode, bool fnHeld) {
    // Cardputer special keycodes from M5Cardputer Keyboard_def.h:
    // KEY_ENTER = 0x28, KEY_BACKSPACE = 0x2a, KEY_TAB = 0x2b
    constexpr uint8_t kCodeEnter = 0x28;
    constexpr uint8_t kCodeBackspace = 0x2a;
    constexpr uint8_t kCodeTab = 0x2b;

    if (fnHeld) {
        switch (baseKeyCode) {
            case '`': return Action::Back;
            case '-':
            case '[': return Action::BrightnessDown;
            case '=':
            case ']': return Action::BrightnessUp;
            case 't':
            case 'b': return Action::ToggleTransport;
            case 'x': return Action::ClearBleBonds;
            case 'o': return Action::DispToggleMode;
            case 'h': return Action::DispOverview;
            case 'p': return Action::DispToggleBlackout;
            case 'i': return Action::DispToggleInfo;
            case 'r': return Action::DispRefresh;
            case ',': return Action::PrevMode;
            case '/': return Action::NextMode;
            case ';': return Action::NavUp;
            case '.': return Action::NavDown;
            case '1': return Action::ModeMedia;
            case '2': return Action::ModeMixer;
            case '3': return Action::ModeMacros;
            case '4': return Action::ModeSystem;
            case '5': return Action::ModeHermes;
            default:  return Action::None;
        }
    }

    switch (baseKeyCode) {
        case '1':            return Action::ModeMedia;
        case '2':            return Action::ModeMixer;
        case '3':            return Action::ModeMacros;
        case '4':            return Action::ModeSystem;
        case '5':            return Action::ModeHermes;
        case kCodeTab:       return Action::NextMode;

        case 'q':            return Action::VolumeDown;
        case 'w':            return Action::VolumeUp;
        case 'a':            return Action::PrevTrack;
        case 'd':            return Action::NextTrack;
        case ' ':            return Action::PlayPause;
        case 'm':            return Action::Mute;

        case '`':            return Action::Back;
        case kCodeBackspace: return Action::Back;
        case kCodeEnter:     return Action::Confirm;
        case ';':            return Action::NavUp;
        case '.':            return Action::NavDown;
        case 'f':            return Action::TogglePin;
        case 'r':            return Action::Refresh;
        case 'e':            return Action::MacroSlotE;
        case 's':            return Action::MacroSlotS;
        case '[':            return Action::PagePrev;
        case ']':            return Action::PageNext;

        default:             return Action::None;
    }
}

}  // namespace carddeck
