#include <Arduino.h>
#include <cstdio>
#include <cstring>

#include "comms/ble_hid.h"
#include "comms/companion_link.h"
#include "comms/transport.h"
#include "comms/usb_hid.h"
#include "core/app_state.h"
#include "core/config.h"
#include "core/storage.h"
#include "hardware/board.h"
#include "hardware/keyboard.h"
#include "ui/renderer.h"

namespace {

using namespace carddeck;

constexpr uint32_t kUnpairConfirmWindowMs = 4000;
constexpr uint32_t kBrightnessSaveDelayMs = 1500;
constexpr uint8_t kMixerVisibleRows = 4;
constexpr int8_t kMasterVolStep = 4;
constexpr int8_t kAppVolStep = 5;

BoardHardware gBoard;
UsbHidTransport gUsbHid;
BleHidTransport gBleHid;
CompanionLink gCompanion;
ConfigStorage gStorage;
KeyboardController gKeyboard;
ui::Renderer gRenderer;
AppState gState;

uint32_t gLastStatusPollMs = 0;
uint32_t gLastAnimFrameMs = 0;
bool gBrightnessDirty = false;
uint32_t gBrightnessChangedMs = 0;

void setToast(const char* text, bool amber, uint32_t nowMs) {
    std::snprintf(gState.toastText, sizeof(gState.toastText), "%s", text);
    gState.toastAmber = amber;
    gState.toastUntilMs = nowMs + kToastDurationMs;
    gState.dirty = true;
}

void setMode(AppMode mode) {
    if (gState.mode != mode) {
        gState.mode = mode;
        if (gState.companion.connected) {
            gCompanion.sendMode(appModeName(mode));
            if (mode == AppMode::Mixer || mode == AppMode::Macros || mode == AppMode::System) {
                gCompanion.sendRefresh();
            }
        }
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

void syncWirelessStatus() {
    gState.device.usbMounted = gUsbHid.isMounted();
    gState.device.cdcConnected = gUsbHid.isCdcConnected();
    gState.device.bleState = gBleHid.state();
    gState.device.bleBondCount = gBleHid.bondCount();
    gState.device.companionConnected = gState.companion.connected;
}

void setActiveTransport(TransportType next, bool persist, uint32_t nowMs) {
    gState.activeTransport = next;
    gState.unpairConfirmUntilMs = 0;

    const bool useBle = (next == TransportType::BleHid);
    gBleHid.setEnabled(useBle);
    if (useBle && gState.device.batteryPercent >= 0) {
        gBleHid.setBatteryLevel(gState.device.batteryPercent);
    }

    if (persist) {
        gStorage.saveTransport(next);
    }

    syncWirelessStatus();
    setToast(useBle ? "TX: BLE HID" : "TX: USB HID", false, nowMs);
    gState.dirty = true;
}

void executeMediaCommand(MediaCommand cmd, uint32_t nowMs) {
    // Strictly send ONLY via the explicitly selected transport to prevent duplicates.
    const bool ok = (gState.activeTransport == TransportType::BleHid)
                        ? gBleHid.sendMediaCommand(cmd)
                        : gUsbHid.sendMediaCommand(cmd);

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
            std::snprintf(buf, sizeof(buf), "%s:%s",
                          transportName(gState.activeTransport),
                          mediaCommandShortLabel(cmd));
            setToast(buf, cmd == MediaCommand::Mute, nowMs);
        } else {
            setToast(gState.activeTransport == TransportType::BleHid ? "NO BLE" : "NO USB",
                     true,
                     nowMs);
        }
    }

    gState.dirty = true;
}

void moveMixerSelection(int8_t delta) {
    MixerState& mix = gState.companion.mixer;
    const uint8_t totalChannels = static_cast<uint8_t>(1 + mix.appCount);
    if (totalChannels == 0) {
        return;
    }

    int16_t next = static_cast<int16_t>(mix.selectedChannel) + delta;
    if (next < 0) next = 0;
    if (next >= totalChannels) next = totalChannels - 1;
    mix.selectedChannel = static_cast<uint8_t>(next);

    if (mix.selectedChannel > 0) {
        std::snprintf(mix.selectedAppId,
                      sizeof(mix.selectedAppId),
                      "%s",
                      mix.apps[mix.selectedChannel - 1].id);
    } else {
        mix.selectedAppId[0] = '\0';
    }

    if (mix.selectedChannel < mix.scrollOffset) {
        mix.scrollOffset = mix.selectedChannel;
    } else if (mix.selectedChannel >= mix.scrollOffset + kMixerVisibleRows) {
        mix.scrollOffset = static_cast<uint8_t>(mix.selectedChannel - kMixerVisibleRows + 1);
    }
    gState.dirty = true;
}

bool handleMixerAction(const InputEvent& ev, uint32_t nowMs) {
    if (!gState.companion.connected) {
        return false;
    }

    MixerState& mix = gState.companion.mixer;
    const bool isMaster = (mix.selectedChannel == 0);
    const char* appId = (!isMaster && (mix.selectedChannel - 1) < mix.appCount)
                            ? mix.apps[mix.selectedChannel - 1].id
                            : "";

    switch (ev.action) {
        case Action::NavUp:
        case Action::PrevTrack:
            moveMixerSelection(-1);
            return true;

        case Action::NavDown:
        case Action::NextTrack:
            moveMixerSelection(+1);
            return true;

        case Action::VolumeDown:
            if (isMaster) {
                gCompanion.sendMasterVolumeDelta(-kMasterVolStep);
            } else if (appId[0] != '\0') {
                gCompanion.sendAppVolumeDelta(appId, -kAppVolStep);
            }
            return true;

        case Action::VolumeUp:
            if (isMaster) {
                gCompanion.sendMasterVolumeDelta(+kMasterVolStep);
            } else if (appId[0] != '\0') {
                gCompanion.sendAppVolumeDelta(appId, +kAppVolStep);
            }
            return true;

        case Action::Mute:
            if (isMaster) {
                gCompanion.sendMasterMuteToggle();
            } else if (appId[0] != '\0') {
                gCompanion.sendAppMuteToggle(appId);
            }
            return true;

        case Action::TogglePin:
        case Action::Confirm:
            if (!isMaster && appId[0] != '\0') {
                const bool wasPinned = mix.apps[mix.selectedChannel - 1].pinned;
                gCompanion.sendAppPinToggle(appId);
                setToast(wasPinned ? "UNPINNED" : "PINNED *", false, nowMs);
            } else {
                setToast("MASTER FIXED", false, nowMs);
            }
            return true;

        case Action::Refresh:
            gCompanion.sendRefresh();
            setToast("SYNCING...", false, nowMs);
            return true;

        default:
            return false;
    }
}

bool handleMacrosAction(const InputEvent& ev, uint32_t nowMs) {
    // Only trigger macros on fresh press (never key-repeat) to avoid accidental double launch
    if (ev.type != KeyEventType::Pressed) {
        return true;
    }
    if (!gState.companion.connected) {
        return false;
    }

    MacrosDeckState& deck = gState.companion.macros;
    if (deck.pageCount == 0) {
        if (ev.action == Action::Refresh) {
            gCompanion.sendRefresh();
            setToast("SYNCING...", false, nowMs);
            return true;
        }
        return false;
    }

    int8_t slot = -1;
    switch (ev.action) {
        case Action::VolumeDown: slot = 0; break;  // Q
        case Action::VolumeUp:   slot = 1; break;  // W
        case Action::MacroSlotE: slot = 2; break;  // E
        case Action::PrevTrack:  slot = 3; break;  // A
        case Action::MacroSlotS: slot = 4; break;  // S
        case Action::NextTrack:  slot = 5; break;  // D

        case Action::PagePrev:
        case Action::NavUp:
            deck.currentPage = (deck.currentPage == 0)
                                   ? static_cast<uint8_t>(deck.pageCount - 1)
                                   : static_cast<uint8_t>(deck.currentPage - 1);
            gState.dirty = true;
            return true;

        case Action::PageNext:
        case Action::NavDown:
        case Action::PlayPause:
            deck.currentPage = static_cast<uint8_t>((deck.currentPage + 1) % deck.pageCount);
            gState.dirty = true;
            return true;

        case Action::Refresh:
            gCompanion.sendRefresh();
            setToast("RELOADING...", false, nowMs);
            return true;

        default:
            return false;
    }

    if (slot >= 0) {
        const MacroPage& page = deck.pages[deck.currentPage];
        if (slot < page.itemCount && page.items[slot].id[0] != '\0') {
            deck.flashSlot = slot;
            deck.flashUntilMs = nowMs + 220;
            gCompanion.sendMacroRun(page.items[slot].id);
            gState.dirty = true;
        } else {
            setToast("EMPTY SLOT", true, nowMs);
        }
        return true;
    }
    return false;
}

bool handleSystemAction(const InputEvent& ev) {
    if (ev.type != KeyEventType::Pressed) {
        return false;
    }
    if (!gState.companion.connected || !gState.companion.sys.valid) {
        return false;
    }

    switch (ev.action) {
        case Action::PrevTrack:
        case Action::NextTrack:
        case Action::NavUp:
        case Action::NavDown:
        case Action::PlayPause:
        case Action::PagePrev:
        case Action::PageNext:
        case Action::Confirm:
            gState.companion.sys.subpage = (gState.companion.sys.subpage == 0) ? 1 : 0;
            gState.dirty = true;
            return true;
        default:
            return false;
    }
}

void handleClearBleBonds(uint32_t nowMs) {
    if (gState.unpairConfirmUntilMs != 0 && nowMs < gState.unpairConfirmUntilMs) {
        gState.unpairConfirmUntilMs = 0;
        const uint8_t removed = gBleHid.clearBonds();
        syncWirelessStatus();
        char buf[20];
        std::snprintf(buf, sizeof(buf), "BONDS CLR:%u", static_cast<unsigned>(removed));
        setToast(buf, true, nowMs);
    } else {
        gState.unpairConfirmUntilMs = nowMs + kUnpairConfirmWindowMs;
        setToast("FN+X:UNPAIR?", true, nowMs);
    }
    gState.dirty = true;
}

void handleAction(const InputEvent& ev, uint32_t nowMs) {
    if (ev.type == KeyEventType::Released) {
        return;
    }

    if (ev.action != Action::ClearBleBonds && gState.unpairConfirmUntilMs != 0) {
        gState.unpairConfirmUntilMs = 0;
        gState.dirty = true;
    }

    // Mode-scoped actions take priority over fallback HID media keys
    if (gState.mode == AppMode::Mixer && handleMixerAction(ev, nowMs)) {
        return;
    }
    if (gState.mode == AppMode::Macros && handleMacrosAction(ev, nowMs)) {
        return;
    }
    if (gState.mode == AppMode::System && handleSystemAction(ev)) {
        return;
    }

    switch (ev.action) {
        case Action::ModeMedia:  setMode(AppMode::Media);  break;
        case Action::ModeMixer:  setMode(AppMode::Mixer);  break;
        case Action::ModeMacros: setMode(AppMode::Macros); break;
        case Action::ModeSystem: setMode(AppMode::System); break;
        case Action::NextMode:   cycleMode(+1);            break;
        case Action::PrevMode:   cycleMode(-1);            break;

        case Action::VolumeDown: executeMediaCommand(MediaCommand::VolumeDown, nowMs); break;
        case Action::VolumeUp:   executeMediaCommand(MediaCommand::VolumeUp, nowMs);   break;
        case Action::PrevTrack:  executeMediaCommand(MediaCommand::PrevTrack, nowMs);  break;
        case Action::NextTrack:  executeMediaCommand(MediaCommand::NextTrack, nowMs);  break;
        case Action::PlayPause:  executeMediaCommand(MediaCommand::PlayPause, nowMs);  break;
        case Action::Mute:       executeMediaCommand(MediaCommand::Mute, nowMs);       break;

        case Action::ToggleTransport: {
            const TransportType next = (gState.activeTransport == TransportType::UsbHid)
                                           ? TransportType::BleHid
                                           : TransportType::UsbHid;
            setActiveTransport(next, true, nowMs);
            break;
        }

        case Action::ClearBleBonds:
            handleClearBleBonds(nowMs);
            break;

        case Action::DispToggleMode:
            if (gState.companion.connected) {
                gCompanion.sendDisplayCommand("toggle_view");
            } else {
                setToast("NO COMPANION", true, nowMs);
            }
            break;

        case Action::DispOverview:
            if (gState.companion.connected) {
                gCompanion.sendDisplayCommand("overview");
            } else {
                setToast("NO COMPANION", true, nowMs);
            }
            break;

        case Action::DispToggleBlackout:
            if (gState.companion.connected) {
                gCompanion.sendDisplayCommand("toggle_blackout");
            } else {
                setToast("NO COMPANION", true, nowMs);
            }
            break;

        case Action::DispToggleInfo:
            if (gState.companion.connected) {
                gCompanion.sendDisplayCommand("toggle_details");
            } else {
                setToast("NO COMPANION", true, nowMs);
            }
            break;

        case Action::DispToggleTheme:
            if (gState.companion.connected) {
                gCompanion.sendDisplayCommand("toggle_theme");
                setToast("TV:THEME", false, nowMs);
            } else {
                setToast("NO COMPANION", true, nowMs);
            }
            break;

        case Action::DispRefresh:
            if (gState.companion.connected) {
                gCompanion.sendDisplayCommand("refresh");
                setToast("TV:REFRESH", false, nowMs);
            } else {
                setToast("NO COMPANION", true, nowMs);
            }
            break;

        case Action::Refresh:
            if (gState.companion.connected) {
                gCompanion.sendRefresh();
                setToast("SYNCING...", false, nowMs);
            }
            break;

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
                if (gState.activeTransport == TransportType::BleHid) {
                    const bool ok = (gState.device.bleState == BleConnectionState::Connected);
                    setToast(ok ? "BLE HID OK" : "BLE PAIRING", !ok, nowMs);
                } else {
                    setToast(gState.device.usbMounted ? "USB HID OK" : "NO USB HOST",
                             !gState.device.usbMounted,
                             nowMs);
                }
            } else {
                setToast("UNAVAILABLE", true, nowMs);
            }
            break;

        case Action::BrightnessDown: {
            gBoard.adjustBrightness(gState.device, -static_cast<int16_t>(kBrightnessStep));
            gBrightnessDirty = true;
            gBrightnessChangedMs = nowMs;
            const uint8_t pct = static_cast<uint8_t>((static_cast<uint16_t>(gState.device.brightness) * 100U) / 255U);
            char buf[16];
            std::snprintf(buf, sizeof(buf), "BRT %u%%", static_cast<unsigned>(pct));
            setToast(buf, false, nowMs);
            break;
        }

        case Action::BrightnessUp: {
            gBoard.adjustBrightness(gState.device, +static_cast<int16_t>(kBrightnessStep));
            gBrightnessDirty = true;
            gBrightnessChangedMs = nowMs;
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
    if (gState.unpairConfirmUntilMs != 0 && nowMs >= gState.unpairConfirmUntilMs) {
        return true;
    }
    if (gState.mode == AppMode::Media) {
        if (gState.media.padFlashUntilMs != 0 && nowMs <= gState.media.padFlashUntilMs + 60) {
            return true;
        }
        if (!gState.companion.connected && gState.media.meterPeak > 0 &&
            (nowMs - gState.media.meterTriggerMs) <= kMeterDecayDurationMs + 60) {
            return true;
        }
        if (gState.media.lastCommand != MediaCommand::None &&
            (nowMs - gState.media.lastCommandMs) <= 4100 &&
            (nowMs - gState.media.lastCommandMs) >= 1450) {
            return true;
        }
    }
    if (gState.mode == AppMode::Macros) {
        if (gState.companion.macros.flashSlot >= 0 &&
            nowMs <= gState.companion.macros.flashUntilMs + 60) {
            return true;
        }
        if (gState.companion.macros.lastAckMsg[0] != '\0' &&
            (nowMs - gState.companion.macros.lastAckMs) >= 2950 &&
            (nowMs - gState.companion.macros.lastAckMs) <= 3150) {
            return true;
        }
    }
    return false;
}

}  // namespace

void setup() {
    gBoard.begin(gState.device);
    gUsbHid.begin();

    PersistedConfig persisted;
    gStorage.load(persisted);
    gBoard.setBrightness(gState.device, persisted.brightness);
    gState.activeTransport = persisted.transport;

    gKeyboard.reset();
    gRenderer.begin();

    gRenderer.showBootSplash(gState.device.boardName);

    if (gState.activeTransport == TransportType::BleHid) {
        gBleHid.setEnabled(true);
        if (gState.device.batteryPercent >= 0) {
            gBleHid.setBatteryLevel(gState.device.batteryPercent);
        }
    }

    delay(550);

    gCompanion.begin(gState.device.boardName, &gBleHid);

    const uint32_t nowMs = millis();
    gState.lastInputMs = nowMs;
    syncWirelessStatus();
    gState.dirty = true;

    gRenderer.render(gState, nowMs);
    gState.dirty = false;
}

void loop() {
    const uint32_t nowMs = millis();
    gBoard.update();
    gBleHid.update(nowMs);

    // 1. Poll bidirectional companion protocol (USB CDC + BLE GATT)
    if (gCompanion.update(gState, nowMs)) {
        if (gState.companion.pendingDispToast[0] != '\0') {
            setToast(gState.companion.pendingDispToast, gState.companion.pendingDispAmber, nowMs);
            gState.companion.pendingDispToast[0] = '\0';
        }
        gState.dirty = true;
    }

    // Execute authorized HID keyboard chord requested by companion macro
    if (gState.companion.pendingHidKey.pending) {
        const uint8_t mod = gState.companion.pendingHidKey.modifiers;
        const uint8_t key = gState.companion.pendingHidKey.key;
        gState.companion.pendingHidKey.pending = false;
        if (gState.activeTransport == TransportType::BleHid) {
            gBleHid.sendKeyCombo(mod, key);
        } else {
            gUsbHid.sendKeyCombo(mod, key);
        }
    }

    // 2. Poll physical matrix keyboard
    InputEvent events[KeyboardController::kMaxEventsPerPoll];
    bool anyPress = false;
    const uint8_t count = gKeyboard.poll(nowMs, events, KeyboardController::kMaxEventsPerPoll, anyPress);

    // 3. Wake-on-input without firing accidental commands/macros
    const bool sideClicked = gBoard.wasSideButtonClicked();
    if (anyPress || sideClicked) {
        gState.lastInputMs = nowMs;
        if (gBoard.wakeIfNeeded(gState.device)) {
            gState.dirty = true;
            gRenderer.render(gState, nowMs);
            gState.dirty = false;
            delay(5);
            return;
        }
    }

    if (sideClicked) {
        setMode(gState.mode == AppMode::System ? AppMode::Media : AppMode::System);
    }

    if (gState.fnHeld != gKeyboard.isFnHeld()) {
        gState.fnHeld = gKeyboard.isFnHeld();
        gState.dirty = true;
    }

    for (uint8_t i = 0; i < count; ++i) {
        if (events[i].action != Action::None) {
            gState.lastInputMs = nowMs;
            handleAction(events[i], nowMs);
        }
    }

    if (gBrightnessDirty && (nowMs - gBrightnessChangedMs) >= kBrightnessSaveDelayMs) {
        gBrightnessDirty = false;
        gStorage.saveBrightness(gState.device.brightness);
    }

    // 4. Periodic hardware & wireless status polling (1 Hz)
    if ((nowMs - gLastStatusPollMs) >= kStatusPollIntervalMs) {
        gLastStatusPollMs = nowMs;
        const bool prevMounted = gState.device.usbMounted;
        const int8_t prevBatt = gState.device.batteryPercent;
        const BleConnectionState prevBle = gState.device.bleState;
        const uint8_t prevBonds = gState.device.bleBondCount;

        gBoard.pollStatus(gState.device, nowMs);
        syncWirelessStatus();

        if (gBleHid.isConnected() && gState.device.batteryPercent >= 0) {
            gBleHid.setBatteryLevel(gState.device.batteryPercent);
        }

        gBoard.updatePowerState(gState.device, nowMs, gState.lastInputMs);

        if (prevMounted != gState.device.usbMounted ||
            prevBatt != gState.device.batteryPercent ||
            prevBle != gState.device.bleState ||
            prevBonds != gState.device.bleBondCount ||
            gState.mode == AppMode::System) {
            gState.dirty = true;
        }
    }

    // 5. Lightweight animation/decay refresh
    if (!gState.dirty && (nowMs - gLastAnimFrameMs) >= kAnimFrameIntervalMs &&
        needsAnimationRefresh(nowMs)) {
        if (gState.toastText[0] != '\0' && nowMs >= gState.toastUntilMs) {
            gState.toastText[0] = '\0';
        }
        if (gState.unpairConfirmUntilMs != 0 && nowMs >= gState.unpairConfirmUntilMs) {
            gState.unpairConfirmUntilMs = 0;
        }
        gState.dirty = true;
    }

    // 6. Render sprite only when needed
    if (gState.dirty) {
        gLastAnimFrameMs = nowMs;
        gRenderer.render(gState, nowMs);
        gState.dirty = false;
    }

    delay(5);
}
