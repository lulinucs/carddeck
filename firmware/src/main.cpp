#include <Arduino.h>
#include <cstdio>
#include <cstring>

#include "comms/transport.h"
#include "comms/usb_hid.h"
#include "core/app_state.h"
#include "core/config.h"
#include "hardware/board.h"
#include "hardware/keyboard.h"
#include "ui/renderer.h"

namespace {

using namespace carddeck;

BoardHardware gBoard;
UsbHidTransport gUsbHid;
KeyboardController gKeyboard;
ui::Renderer gRenderer;
AppState gState;

uint32_t gLastStatusPollMs = 0;
uint32_t gLastAnimFrameMs = 0;

void setToast(const char* text, bool amber, uint32_t nowMs) {
    std::snprintf(gState.toastText, sizeof(gState.toastText), "%s", text);
    gState.toastAmber = amber;
    gState.toastUntilMs = nowMs + kToastDurationMs;
    gState.dirty = true;
}

void setMode(AppMode mode) {
    if (gState.mode != mode) {
        gState.mode = mode;
        gState.dirty = true;
    }
}

void cycleMode(int8_t delta) {
    const int8_t count = static_cast<int8_t>(AppMode::Count);
    int8_t next = (static_cast<int8_t>(gState.mode) + delta + count) % count;
    setMode(static_cast<AppMode>(next));
}

MediaPadId padForMediaCommand(MediaCommand cmd) {
    switch (cmd) {
        case MediaCommand::VolumeDown: return MediaPadId::VolDown;
        case MediaCommand::VolumeUp:   return MediaPadId::VolUp;
        case MediaCommand::PrevTrack:  return MediaPadId::Prev;
        case MediaCommand::PlayPause:  return MediaPadId::PlayPause;
        case MediaCommand::NextTrack:  return MediaPadId::Next;
        case MediaCommand::Mute:       return MediaPadId::Mute;
        default:                       return MediaPadId::None;
    }
}

uint8_t meterPeakForCommand(MediaCommand cmd) {
    switch (cmd) {
        case MediaCommand::VolumeUp:   return 16;
        case MediaCommand::VolumeDown: return 9;
        case MediaCommand::Mute:       return 18;
        case MediaCommand::PlayPause:  return 14;
        case MediaCommand::NextTrack:  return 12;
        case MediaCommand::PrevTrack:  return 12;
        default:                       return 10;
    }
}

void executeMediaCommand(MediaCommand cmd, uint32_t nowMs) {
    const bool ok = gUsbHid.sendMediaCommand(cmd);

    gState.media.lastCommand = cmd;
    gState.media.lastCommandOk = ok;
    gState.media.lastCommandMs = nowMs;
    if (ok) {
        gState.media.txCount++;
    }

    gState.media.activePad = padForMediaCommand(cmd);
    gState.media.padFlashUntilMs = nowMs + kKeyFlashDurationMs;

    gState.media.meterPeak = ok ? meterPeakForCommand(cmd) : 18;
    gState.media.meterAmber = (!ok || cmd == MediaCommand::Mute);
    gState.media.meterTriggerMs = nowMs;

    if (gState.mode != AppMode::Media) {
        char buf[16];
        if (ok) {
            std::snprintf(buf, sizeof(buf), "HID:%s", mediaCommandShortLabel(cmd));
            setToast(buf, cmd == MediaCommand::Mute, nowMs);
        } else {
            setToast("NO USB HOST", true, nowMs);
        }
    }

    gState.dirty = true;
}

void handleAction(const InputEvent& ev, uint32_t nowMs) {
    if (ev.type == KeyEventType::Released) {
        return;
    }

    switch (ev.action) {
        case Action::ModeMedia:  setMode(AppMode::Media);  break;
        case Action::ModeMixer:  setMode(AppMode::Mixer);  break;
        case Action::ModeMacros: setMode(AppMode::Macros); break;
        case Action::ModeSystem: setMode(AppMode::System); break;
        case Action::ModeHermes: setMode(AppMode::Hermes); break;
        case Action::NextMode:   cycleMode(+1);            break;
        case Action::PrevMode:   cycleMode(-1);            break;

        case Action::VolumeDown: executeMediaCommand(MediaCommand::VolumeDown, nowMs); break;
        case Action::VolumeUp:   executeMediaCommand(MediaCommand::VolumeUp, nowMs);   break;
        case Action::PrevTrack:  executeMediaCommand(MediaCommand::PrevTrack, nowMs);  break;
        case Action::NextTrack:  executeMediaCommand(MediaCommand::NextTrack, nowMs);  break;
        case Action::PlayPause:  executeMediaCommand(MediaCommand::PlayPause, nowMs);  break;
        case Action::Mute:       executeMediaCommand(MediaCommand::Mute, nowMs);       break;

        case Action::Back:
            if (gState.mode != AppMode::Media) {
                setMode(AppMode::Media);
            } else if (gState.toastText[0] != '\0') {
                gState.toastText[0] = '\0';
                gState.dirty = true;
            }
            break;

        case Action::Confirm:
            if (gState.mode == AppMode::Media) {
                setToast(gState.device.usbMounted ? "USB HID OK" : "NO USB HOST",
                         !gState.device.usbMounted,
                         nowMs);
            } else {
                setToast("UNAVAILABLE", true, nowMs);
            }
            break;

        case Action::BrightnessDown: {
            gBoard.adjustBrightness(gState.device, -static_cast<int16_t>(kBrightnessStep));
            const uint8_t pct = static_cast<uint8_t>((static_cast<uint16_t>(gState.device.brightness) * 100U) / 255U);
            char buf[16];
            std::snprintf(buf, sizeof(buf), "BRT %u%%", static_cast<unsigned>(pct));
            setToast(buf, false, nowMs);
            break;
        }

        case Action::BrightnessUp: {
            gBoard.adjustBrightness(gState.device, +static_cast<int16_t>(kBrightnessStep));
            const uint8_t pct = static_cast<uint8_t>((static_cast<uint16_t>(gState.device.brightness) * 100U) / 255U);
            char buf[16];
            std::snprintf(buf, sizeof(buf), "BRT %u%%", static_cast<unsigned>(pct));
            setToast(buf, false, nowMs);
            break;
        }

        default:
            break;
    }
}

bool needsAnimationRefresh(uint32_t nowMs) {
    if (gState.toastText[0] != '\0' && nowMs >= gState.toastUntilMs) {
        return true;
    }
    if (gState.mode == AppMode::Media) {
        if (gState.media.padFlashUntilMs != 0 && nowMs <= gState.media.padFlashUntilMs + 60) {
            return true;
        }
        if (gState.media.meterPeak > 0 &&
            (nowMs - gState.media.meterTriggerMs) <= kMeterDecayDurationMs + 60) {
            return true;
        }
        if (gState.media.lastCommand != MediaCommand::None &&
            (nowMs - gState.media.lastCommandMs) <= 4100 &&
            (nowMs - gState.media.lastCommandMs) >= 1450) {
            return true;
        }
    }
    return false;
}

}  // namespace

void setup() {
    gBoard.begin(gState.device);
    gUsbHid.begin();
    gKeyboard.reset();
    gRenderer.begin();

    gRenderer.showBootSplash(gState.device.boardName);
    delay(650);

    const uint32_t nowMs = millis();
    gState.lastInputMs = nowMs;
    gState.device.usbMounted = gUsbHid.isMounted();
    gState.device.cdcConnected = gUsbHid.isCdcConnected();
    gState.dirty = true;

    Serial.printf("[CardDeck] v%s ready | board=%s | usb_mounted=%d\r\n",
                  CARDDECK_VERSION,
                  gState.device.boardName,
                  gState.device.usbMounted ? 1 : 0);

    gRenderer.render(gState, nowMs);
    gState.dirty = false;
}

void loop() {
    const uint32_t nowMs = millis();
    gBoard.update();

    // 1. Poll physical matrix keyboard
    InputEvent events[KeyboardController::kMaxEventsPerPoll];
    bool anyPress = false;
    const uint8_t count = gKeyboard.poll(nowMs, events, KeyboardController::kMaxEventsPerPoll, anyPress);

    // 2. Wake-on-input without firing accidental commands/macros
    const bool sideClicked = gBoard.wasSideButtonClicked();
    if (anyPress || sideClicked) {
        gState.lastInputMs = nowMs;
        if (gBoard.wakeIfNeeded(gState.device)) {
            gState.dirty = true;
            // Swallow this wake input so it never triggers an unintended action.
            gRenderer.render(gState, nowMs);
            gState.dirty = false;
            delay(5);
            return;
        }
    }

    if (sideClicked) {
        setMode(gState.mode == AppMode::System ? AppMode::Media : AppMode::System);
    }

    // Track Fn visual state
    if (gState.fnHeld != gKeyboard.isFnHeld()) {
        gState.fnHeld = gKeyboard.isFnHeld();
        gState.dirty = true;
    }

    // Dispatch debounced key actions
    for (uint8_t i = 0; i < count; ++i) {
        if (events[i].action != Action::None) {
            gState.lastInputMs = nowMs;
            handleAction(events[i], nowMs);
        }
    }

    // 3. Periodic hardware & USB status polling (1 Hz)
    if ((nowMs - gLastStatusPollMs) >= kStatusPollIntervalMs) {
        gLastStatusPollMs = nowMs;
        const bool prevMounted = gState.device.usbMounted;
        const int8_t prevBatt = gState.device.batteryPercent;

        gBoard.pollStatus(gState.device, nowMs);
        gState.device.usbMounted = gUsbHid.isMounted();
        gState.device.cdcConnected = gUsbHid.isCdcConnected();
        gBoard.updatePowerState(gState.device, nowMs, gState.lastInputMs);

        if (prevMounted != gState.device.usbMounted ||
            prevBatt != gState.device.batteryPercent ||
            gState.mode == AppMode::System) {
            gState.dirty = true;
        }
    }

    // 4. Lightweight animation/decay refresh
    if (!gState.dirty && (nowMs - gLastAnimFrameMs) >= kAnimFrameIntervalMs &&
        needsAnimationRefresh(nowMs)) {
        if (gState.toastText[0] != '\0' && nowMs >= gState.toastUntilMs) {
            gState.toastText[0] = '\0';
        }
        gState.dirty = true;
    }

    // 5. Render sprite only when needed
    if (gState.dirty) {
        gLastAnimFrameMs = nowMs;
        gRenderer.render(gState, nowMs);
        gState.dirty = false;
    }

    delay(5);
}
