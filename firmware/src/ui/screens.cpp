#include "ui/screens.h"

#include <cstdio>
#include "core/config.h"
#include "ui/theme.h"

namespace carddeck {
namespace ui {

void drawSegmentedBar(M5Canvas& canvas,
                      int16_t x,
                      int16_t y,
                      uint8_t totalSegments,
                      uint8_t activeSegments,
                      int16_t segW,
                      int16_t segH,
                      int16_t gap,
                      uint16_t activeColor,
                      uint16_t inactiveColor) {
    for (uint8_t i = 0; i < totalSegments; ++i) {
        const int16_t sx = x + static_cast<int16_t>(i) * (segW + gap);
        const bool lit = (i < activeSegments);
        canvas.fillRect(sx, y, segW, segH, lit ? activeColor : inactiveColor);
    }
}

namespace {

void drawModeHeader(M5Canvas& canvas,
                    const char* leftTitle,
                    const char* rightBadge,
                    uint16_t rightColor) {
    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenBright, theme::kBg);
    canvas.drawString(leftTitle, 5, 20);

    canvas.setTextDatum(top_right);
    canvas.setTextColor(rightColor, theme::kBg);
    canvas.drawString(rightBadge, kScreenWidth - 5, 20);
}

void drawMediaPad(M5Canvas& canvas,
                  int16_t x,
                  int16_t y,
                  int16_t w,
                  int16_t h,
                  const char* keyCap,
                  const char* label,
                  bool active,
                  bool amberAccent) {
    const uint16_t accent = amberAccent ? theme::kAmberBright : theme::kGreenBright;
    const uint16_t bg = active ? accent : theme::kPanelBg;
    const uint16_t border = active ? accent : (amberAccent ? theme::kAmberDim : theme::kGreenDim);
    const uint16_t keyFg = active ? theme::kDarkText : accent;
    const uint16_t lblFg = active ? theme::kDarkText : theme::kGreenMid;

    canvas.fillRect(x, y, w, h, bg);
    canvas.drawRect(x, y, w, h, border);

    canvas.setTextDatum(top_center);
    canvas.setTextColor(keyFg, bg);
    canvas.drawString(keyCap, x + w / 2, y + 3);

    canvas.setTextColor(lblFg, bg);
    canvas.drawString(label, x + w / 2, y + 13);
}

uint8_t computeMeterLevel(const MediaDeckState& media, uint32_t nowMs) {
    if (media.meterPeak == 0 || media.meterTriggerMs == 0) {
        return 0;
    }
    const uint32_t elapsed = nowMs - media.meterTriggerMs;
    if (elapsed >= kMeterDecayDurationMs) {
        return 0;
    }
    const uint32_t remaining = kMeterDecayDurationMs - elapsed;
    return static_cast<uint8_t>((static_cast<uint32_t>(media.meterPeak) * remaining) /
                                kMeterDecayDurationMs);
}

}  // namespace

void drawMediaScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs) {
    drawModeHeader(canvas, "MEDIA DECK", "COMP:OFFLINE", theme::kAmberBright);

    // Track & transport status box
    canvas.fillRect(4, 30, 232, 23, theme::kPanelBg);
    canvas.drawRect(4, 30, 232, 23, theme::kGreenDim);

    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
    canvas.drawString("TRK:", 8, 33);
    canvas.setTextColor(theme::kAmberMid, theme::kPanelBg);
    canvas.drawString("-- (NEEDS COMPANION)", 36, 33);

    canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
    canvas.drawString("HID:", 8, 43);
    if (state.activeTransport == TransportType::BleHid) {
        if (state.device.bleState == BleConnectionState::Connected) {
            canvas.setTextColor(theme::kGreenBright, theme::kPanelBg);
            canvas.drawString("BLE HID CONNECTED (USB MUTED)", 36, 43);
        } else {
            canvas.setTextColor(theme::kAmberBright, theme::kPanelBg);
            canvas.drawString("BLE ADV: \"CardDeck\" (PAIRING)", 36, 43);
        }
    } else {
        if (state.device.usbMounted) {
            canvas.setTextColor(theme::kGreenBright, theme::kPanelBg);
            canvas.drawString("USB HID READY (BLE STANDBY)", 36, 43);
        } else {
            canvas.setTextColor(theme::kAmberBright, theme::kPanelBg);
            canvas.drawString("NO USB HOST (FN+T FOR BLE)", 36, 43);
        }
    }

    // Output activity meter + last command readout
    canvas.fillRect(4, 57, 232, 18, theme::kBg);
    canvas.drawRect(4, 57, 232, 18, theme::kGreenDim);

    canvas.setTextDatum(middle_left);
    canvas.setTextColor(theme::kGreenMid, theme::kBg);
    canvas.drawString("OUT", 8, 66);

    const uint8_t level = computeMeterLevel(state.media, nowMs);
    const uint16_t meterColor =
        (!state.media.lastCommandOk || state.media.meterAmber)
            ? theme::kAmberBright
            : theme::kGreenBright;
    drawSegmentedBar(canvas, 32, 60, 18, level, 6, 12, 2, meterColor, theme::kGreenFaint);

    // Command tag pill
    const bool cmdRecent = (state.media.lastCommand != MediaCommand::None) &&
                           ((nowMs - state.media.lastCommandMs) < 1500);
    const uint16_t pillBorder = (!state.media.lastCommandOk && cmdRecent)
                                    ? theme::kAlertRed
                                    : (cmdRecent ? meterColor : theme::kGreenDim);
    const uint16_t pillText = (!state.media.lastCommandOk && cmdRecent)
                                  ? theme::kAlertRed
                                  : (cmdRecent ? meterColor : theme::kGreenMid);
    canvas.fillRect(180, 59, 52, 14, theme::kPanelBg);
    canvas.drawRect(180, 59, 52, 14, pillBorder);

    const char* shortTag = "IDLE";
    if (cmdRecent) {
        if (state.media.lastCommandOk) {
            shortTag = mediaCommandShortLabel(state.media.lastCommand);
        } else {
            shortTag = (state.activeTransport == TransportType::BleHid) ? "NOBLE" : "NOUSB";
        }
    }
    canvas.setTextDatum(middle_center);
    canvas.setTextColor(pillText, theme::kPanelBg);
    canvas.drawString(shortTag, 206, 66);

    // 6 interactive hardware key pads
    const bool flashActive = (nowMs < state.media.padFlashUntilMs);
    const MediaPadId activePad = flashActive ? state.media.activePad : MediaPadId::None;

    struct PadDef {
        MediaPadId id;
        const char* key;
        const char* lbl;
        bool amber;
    };
    const PadDef pads[6] = {
        {MediaPadId::VolDown,   "Q",   "VOL-", false},
        {MediaPadId::VolUp,     "W",   "VOL+", false},
        {MediaPadId::Prev,      "A",   "|<<",  false},
        {MediaPadId::PlayPause, "SPC", ">||",  false},
        {MediaPadId::Next,      "D",   ">>|",  false},
        {MediaPadId::Mute,      "M",   "MUTE", true},
    };

    for (int i = 0; i < 6; ++i) {
        const int16_t px = 4 + i * 39;  // 36px width + 3px gap
        drawMediaPad(canvas,
                     px,
                     79,
                     36,
                     24,
                     pads[i].key,
                     pads[i].lbl,
                     activePad == pads[i].id,
                     pads[i].amber);
    }

    // Bottom hint / last TX line
    canvas.setTextDatum(top_left);
    char line[44];
    if (state.unpairConfirmUntilMs != 0 && nowMs < state.unpairConfirmUntilMs) {
        std::snprintf(line, sizeof(line), "CONFIRM: PRESS FN+X TO CLEAR BONDS");
        canvas.setTextColor(theme::kAmberBright, theme::kBg);
    } else if (state.media.lastCommand != MediaCommand::None &&
               (nowMs - state.media.lastCommandMs) < 4000) {
        if (state.media.lastCommandOk) {
            std::snprintf(line,
                          sizeof(line),
                          "%s #%lu: %s",
                          transportName(state.activeTransport),
                          static_cast<unsigned long>(state.media.txCount),
                          mediaCommandLongLabel(state.media.lastCommand));
            canvas.setTextColor(theme::kGreenMid, theme::kBg);
        } else {
            std::snprintf(line,
                          sizeof(line),
                          (state.activeTransport == TransportType::BleHid)
                              ? "ERR: BLE NOT CONNECTED"
                              : "ERR: USB HID NOT MOUNTED");
            canvas.setTextColor(theme::kAmberBright, theme::kBg);
        }
    } else {
        std::snprintf(line, sizeof(line), "FN+T:USB/BLE  FN+X:UNPAIR  FN -/=");
        canvas.setTextColor(theme::kGreenDim, theme::kBg);
    }
    canvas.drawString(line, 5, 107);
}

void drawMixerScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs) {
    (void)nowMs;
    drawModeHeader(canvas, "AUDIO MIXER", "PHASE 3", theme::kAmberBright);

    // Explicit unavailability notice
    canvas.fillRect(4, 30, 232, 24, theme::kPanelBg);
    canvas.drawRect(4, 30, 232, 24, theme::kAmberMid);
    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kAmberBright, theme::kPanelBg);
    canvas.drawString("UNAVAILABLE: COMPANION OFFLINE", 10, 34);
    canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
    canvas.drawString("REQUIRES WINDOWS AUDIO SERVICE", 10, 44);

    // Unlit channel strip blueprint (zero fake percentages)
    canvas.fillRect(4, 58, 232, 46, theme::kBg);
    canvas.drawRect(4, 58, 232, 46, theme::kGreenDim);

    const char* slots[4] = {"MASTER", "APP 01", "APP 02", "APP 03"};
    for (int i = 0; i < 4; ++i) {
        const int16_t ry = 62 + i * 10;
        canvas.setTextDatum(top_left);
        canvas.setTextColor(i == 0 ? theme::kGreenMid : theme::kGreenDim, theme::kBg);
        canvas.drawString(slots[i], 9, ry);

        drawSegmentedBar(canvas, 54, ry + 1, 18, 0, 6, 6, 2, theme::kGreenBright, theme::kGreenFaint);

        canvas.setTextDatum(top_right);
        canvas.setTextColor(theme::kGreenDim, theme::kBg);
        canvas.drawString("--%", 231, ry);
    }

    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenDim, theme::kBg);
    const bool activeReady =
        (state.activeTransport == TransportType::BleHid)
            ? (state.device.bleState == BleConnectionState::Connected)
            : state.device.usbMounted;
    char mixHint[40];
    std::snprintf(mixHint,
                  sizeof(mixHint),
                  "Q/W/M:%s %s | ESC:MEDIA",
                  transportName(state.activeTransport),
                  activeReady ? "OK" : "--");
    canvas.drawString(mixHint, 5, 107);
}

void drawMacrosScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs) {
    (void)state;
    (void)nowMs;
    drawModeHeader(canvas, "MACRO DECK", "PHASE 4 PG 0/0", theme::kAmberBright);

    // 2x3 unconfigured deck pads
    for (int row = 0; row < 2; ++row) {
        for (int col = 0; col < 3; ++col) {
            const int idx = row * 3 + col + 1;
            const int16_t px = 4 + col * 79;
            const int16_t py = 31 + row * 26;
            canvas.fillRect(px, py, 74, 22, theme::kPanelBg);
            canvas.drawRect(px, py, 74, 22, theme::kGreenDim);

            char slotLabel[12];
            std::snprintf(slotLabel, sizeof(slotLabel), "[%02d] ---", idx);
            canvas.setTextDatum(middle_center);
            canvas.setTextColor(theme::kGreenDim, theme::kPanelBg);
            canvas.drawString(slotLabel, px + 37, py + 11);
        }
    }

    // Unavailability banner
    canvas.fillRect(4, 86, 232, 18, theme::kPanelBg);
    canvas.drawRect(4, 86, 232, 18, theme::kAmberMid);
    canvas.setTextDatum(middle_center);
    canvas.setTextColor(theme::kAmberBright, theme::kPanelBg);
    canvas.drawString("CONFIG NOT LOADED (PHASE 4)", 120, 95);

    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenDim, theme::kBg);
    canvas.drawString("LOCAL ACTIONS ONLY | ESC:MEDIA", 5, 107);
}

void drawSystemScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs) {
    (void)nowMs;
    // Top panel: PC Telemetry (explicitly N/A until Phase 4)
    canvas.fillRect(4, 20, 232, 37, theme::kPanelBg);
    canvas.drawRect(4, 20, 232, 37, theme::kAmberDim);

    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
    canvas.drawString("PC TELEMETRY", 8, 23);
    canvas.setTextDatum(top_right);
    canvas.setTextColor(theme::kAmberBright, theme::kPanelBg);
    canvas.drawString("OFFLINE [PH4]", 232, 23);

    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenDim, theme::kPanelBg);
    canvas.drawString("CPU: N/A", 8, 35);
    canvas.drawString("GPU: N/A", 124, 35);
    canvas.drawString("RAM: N/A", 8, 45);
    canvas.drawString("NET: N/A", 124, 45);

    // Bottom panel: Real local Cardputer hardware diagnostics
    canvas.fillRect(4, 61, 232, 53, theme::kPanelBg);
    canvas.drawRect(4, 61, 232, 53, theme::kGreenMid);

    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenBright, theme::kPanelBg);
    canvas.drawString("DEVICE DIAGNOSTICS", 8, 64);
    canvas.setTextDatum(top_right);
    canvas.setTextColor(theme::kGreenBright, theme::kPanelBg);
    canvas.drawString("LIVE", 232, 64);

    char buf[44];
    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);

    std::snprintf(buf, sizeof(buf), "HW  : %s  v%s", state.device.boardName, CARDDECK_VERSION);
    canvas.drawString(buf, 8, 76);

    if (state.device.batteryPercent >= 0) {
        std::snprintf(buf,
                      sizeof(buf),
                      "BATT: %d%% (%dmV)",
                      static_cast<int>(state.device.batteryPercent),
                      static_cast<int>(state.device.batteryMv));
    } else {
        std::snprintf(buf, sizeof(buf), "BATT: N/A");
    }
    canvas.drawString(buf, 8, 86);

    const uint32_t up = state.device.uptimeSec;
    const uint32_t hrs = up / 3600UL;
    const uint32_t mins = (up % 3600UL) / 60UL;
    const uint32_t secs = up % 60UL;
    const uint8_t brtPct = static_cast<uint8_t>((static_cast<uint16_t>(state.device.brightness) * 100U) / 255U);

    const bool activeOk =
        (state.activeTransport == TransportType::BleHid)
            ? (state.device.bleState == BleConnectionState::Connected)
            : state.device.usbMounted;
    canvas.setTextColor(activeOk ? theme::kGreenBright : theme::kAmberBright, theme::kPanelBg);
    std::snprintf(buf,
                  sizeof(buf),
                  "TX:%s  BLE:%s(B%u)",
                  transportName(state.activeTransport),
                  bleStateLabel(state.device.bleState),
                  static_cast<unsigned>(state.device.bleBondCount));
    canvas.drawString(buf, 8, 96);

    canvas.setTextDatum(top_right);
    canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
    std::snprintf(buf,
                  sizeof(buf),
                  "B:%u%% %02lu:%02lu",
                  static_cast<unsigned>(brtPct),
                  static_cast<unsigned long>(hrs * 60UL + mins),
                  static_cast<unsigned long>(secs));
    canvas.drawString(buf, 232, 96);
}

void drawHermesScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs) {
    (void)state;
    (void)nowMs;
    drawModeHeader(canvas, "HERMES AGENT", "PHASE 5 STANDBY", theme::kAmberBright);

    canvas.fillRect(4, 30, 232, 57, theme::kPanelBg);
    canvas.drawRect(4, 30, 232, 57, theme::kGreenDim);

    const char* providers[3] = {"CODEX      ", "CLAUDE     ", "ANTIGRAVITY"};
    for (int i = 0; i < 3; ++i) {
        const int16_t ry = 35 + i * 12;
        canvas.setTextDatum(top_left);
        canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
        canvas.drawString(providers[i], 9, ry);

        drawSegmentedBar(canvas, 82, ry + 1, 14, 0, 7, 6, 2, theme::kGreenBright, theme::kGreenFaint);

        canvas.setTextDatum(top_right);
        canvas.setTextColor(theme::kGreenDim, theme::kPanelBg);
        canvas.drawString("--", 231, ry);
    }

    canvas.drawFastHLine(8, 72, 224, theme::kGreenFaint);
    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenDim, theme::kPanelBg);
    canvas.drawString("AGENTS: STANDBY   TASKS: --", 9, 76);

    canvas.fillRect(4, 91, 232, 15, theme::kPanelBg);
    canvas.drawRect(4, 91, 232, 15, theme::kAmberMid);
    canvas.setTextDatum(middle_center);
    canvas.setTextColor(theme::kAmberBright, theme::kPanelBg);
    canvas.drawString("RESERVED — NO LIVE INTEGRATION", 120, 98);

    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenDim, theme::kBg);
    canvas.drawString("ZERO CREDENTIALS | ESC:MEDIA", 5, 108);
}

}  // namespace ui
}  // namespace carddeck
