#include "ui/screens.h"

#include <cstdio>
#include <cstring>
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
    const bool compLive = state.companion.connected;
    drawModeHeader(canvas,
                   "MEDIA DECK",
                   compLive ? "COMP:LIVE" : "COMP:OFFLINE",
                   compLive ? theme::kGreenBright : theme::kAmberBright);

    // Track & transport status box
    canvas.fillRect(4, 30, 232, 23, theme::kPanelBg);
    canvas.drawRect(4, 30, 232, 23, compLive ? theme::kGreenMid : theme::kGreenDim);

    canvas.setTextDatum(top_left);
    if (compLive) {
        const CompanionMediaInfo& np = state.companion.now;
        const bool isPlay = (std::strcmp(np.status, "PLAY") == 0);
        const bool isPause = (std::strcmp(np.status, "PAUSE") == 0);
        const bool hasTitle = (np.title[0] != '\0');

        const char* stIcon = isPlay ? ">" : (isPause ? "||" : "--");
        const uint16_t stColor =
            isPlay ? theme::kGreenBright : (isPause ? theme::kAmberBright : theme::kGreenDim);
        canvas.setTextColor(stColor, theme::kPanelBg);
        canvas.drawString(stIcon, 8, 33);

        char titleBuf[36];
        if (hasTitle) {
            std::snprintf(titleBuf, sizeof(titleBuf), "%.33s", np.title);
            canvas.setTextColor(theme::kGreenBright, theme::kPanelBg);
        } else {
            std::snprintf(titleBuf, sizeof(titleBuf), "NO ACTIVE MEDIA SESSION");
            canvas.setTextColor(theme::kGreenDim, theme::kPanelBg);
        }
        canvas.drawString(titleBuf, 26, 33);

        char subBuf[40];
        if (np.artist[0] != '\0' && np.app[0] != '\0') {
            std::snprintf(subBuf, sizeof(subBuf), "%.21s [%.11s]", np.artist, np.app);
            canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
        } else if (np.artist[0] != '\0') {
            std::snprintf(subBuf, sizeof(subBuf), "%.35s", np.artist);
            canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
        } else if (np.app[0] != '\0') {
            std::snprintf(subBuf, sizeof(subBuf), "SRC: %.28s", np.app);
            canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
        } else {
            std::snprintf(subBuf,
                          sizeof(subBuf),
                          "%s HID + PC AUDIO SYNCED",
                          transportName(state.activeTransport));
            canvas.setTextColor(theme::kGreenDim, theme::kPanelBg);
        }
        canvas.drawString(subBuf, 8, 43);
    } else {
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
    }

    // Real Windows Master Volume bar (when companion live) OR HID activity bar
    canvas.fillRect(4, 57, 232, 18, theme::kBg);
    canvas.drawRect(4, 57, 232, 18, theme::kGreenDim);

    const bool hasRealVol = compLive && state.companion.mixer.masterVolume >= 0;

    canvas.setTextDatum(middle_left);
    canvas.setTextColor(theme::kGreenMid, theme::kBg);
    canvas.drawString(hasRealVol ? "VOL" : "OUT", 8, 66);

    uint8_t level = 0;
    uint16_t meterColor = theme::kGreenBright;
    char pillBuf[10] = "IDLE";
    uint16_t pillBorder = theme::kGreenDim;
    uint16_t pillText = theme::kGreenMid;

    if (hasRealVol) {
        const int8_t mv = state.companion.mixer.masterVolume;
        const bool muted = state.companion.mixer.masterMuted;
        level = static_cast<uint8_t>((static_cast<int>(mv) * 18 + 50) / 100);
        if (level > 18) level = 18;
        meterColor = muted ? theme::kAmberDim : theme::kGreenBright;

        if (muted) {
            std::snprintf(pillBuf, sizeof(pillBuf), "MUTE");
            pillBorder = theme::kAmberBright;
            pillText = theme::kAmberBright;
        } else {
            std::snprintf(pillBuf, sizeof(pillBuf), "%d%%", static_cast<int>(mv));
            pillBorder = theme::kGreenMid;
            pillText = theme::kGreenBright;
        }
    } else {
        level = computeMeterLevel(state.media, nowMs);
        meterColor = (!state.media.lastCommandOk || state.media.meterAmber)
                         ? theme::kAmberBright
                         : theme::kGreenBright;
        const bool cmdRecent = (state.media.lastCommand != MediaCommand::None) &&
                               ((nowMs - state.media.lastCommandMs) < 1500);
        if (cmdRecent) {
            if (state.media.lastCommandOk) {
                std::snprintf(pillBuf, sizeof(pillBuf), "%s", mediaCommandShortLabel(state.media.lastCommand));
                pillBorder = meterColor;
                pillText = meterColor;
            } else {
                std::snprintf(pillBuf,
                              sizeof(pillBuf),
                              "%s",
                              (state.activeTransport == TransportType::BleHid) ? "NOBLE" : "NOUSB");
                pillBorder = theme::kAlertRed;
                pillText = theme::kAlertRed;
            }
        }
    }

    drawSegmentedBar(canvas, 32, 60, 18, level, 6, 12, 2, meterColor, theme::kGreenFaint);

    canvas.fillRect(180, 59, 52, 14, theme::kPanelBg);
    canvas.drawRect(180, 59, 52, 14, pillBorder);
    canvas.setTextDatum(middle_center);
    canvas.setTextColor(pillText, theme::kPanelBg);
    canvas.drawString(pillBuf, 206, 66);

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

    if (!state.companion.connected) {
        drawModeHeader(canvas, "AUDIO MIXER", "COMP:OFFLINE", theme::kAmberBright);

        // Explicit unavailability notice
        canvas.fillRect(4, 30, 232, 24, theme::kPanelBg);
        canvas.drawRect(4, 30, 232, 24, theme::kAmberMid);
        canvas.setTextDatum(top_left);
        canvas.setTextColor(theme::kAmberBright, theme::kPanelBg);
        canvas.drawString("WAITING FOR WINDOWS COMPANION", 10, 34);
        canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
        canvas.drawString("RUN companion/run.ps1 OVER USB", 10, 44);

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
        return;
    }

    // Live interactive Windows Audio Mixer
    const MixerState& mix = state.companion.mixer;
    const uint8_t totalChannels = static_cast<uint8_t>(1 + mix.appCount);

    char badge[20];
    std::snprintf(badge, sizeof(badge), "%u APPS [LIVE]", static_cast<unsigned>(mix.appCount));
    drawModeHeader(canvas, "AUDIO MIXER", badge, theme::kGreenBright);

    canvas.fillRect(4, 30, 232, 74, theme::kBg);
    canvas.drawRect(4, 30, 232, 74, theme::kGreenDim);

    constexpr uint8_t kVisibleRows = 4;
    for (uint8_t row = 0; row < kVisibleRows; ++row) {
        const uint8_t chIdx = static_cast<uint8_t>(mix.scrollOffset + row);
        const int16_t ry = 32 + static_cast<int16_t>(row) * 18;

        if (chIdx >= totalChannels) {
            break;
        }

        const bool selected = (chIdx == mix.selectedChannel);
        const bool isMaster = (chIdx == 0);
        const char* name = isMaster ? "MASTER" : mix.apps[chIdx - 1].name;
        const int8_t vol = isMaster ? mix.masterVolume : mix.apps[chIdx - 1].volume;
        const bool muted = isMaster ? mix.masterMuted : mix.apps[chIdx - 1].muted;
        const bool pinned = isMaster ? false : mix.apps[chIdx - 1].pinned;

        const uint16_t rowBg = selected ? theme::kPanelBg : theme::kBg;
        if (selected) {
            canvas.fillRect(6, ry, 226, 16, rowBg);
            canvas.drawRect(6, ry, 226, 16, muted ? theme::kAmberBright : theme::kGreenBright);
        }

        // Selector + pin marker + channel label
        canvas.setTextDatum(middle_left);
        if (selected) {
            canvas.setTextColor(muted ? theme::kAmberBright : theme::kGreenBright, rowBg);
            canvas.drawString(">", 8, ry + 8);
        }
        if (pinned) {
            canvas.setTextColor(theme::kAmberBright, rowBg);
            canvas.drawString("*", 15, ry + 8);
        }

        char labelBuf[12];
        std::snprintf(labelBuf, sizeof(labelBuf), "%.9s", name);
        const uint16_t lblColor =
            selected ? (muted ? theme::kAmberBright : theme::kGreenBright)
                     : (isMaster ? theme::kGreenBright : theme::kGreenMid);
        canvas.setTextColor(lblColor, rowBg);
        canvas.drawString(labelBuf, 22, ry + 8);

        // 14-segment live volume bar
        uint8_t segs = 0;
        if (vol > 0) {
            segs = static_cast<uint8_t>((static_cast<int>(vol) * 14 + 50) / 100);
            if (segs > 14) segs = 14;
        }
        const uint16_t barColor =
            muted ? theme::kAmberDim
                  : (selected ? theme::kGreenBright : theme::kGreenMid);
        drawSegmentedBar(canvas, 82, ry + 4, 14, segs, 6, 8, 2, barColor, theme::kGreenFaint);

        // Numeric percentage or MUT
        char pctBuf[8];
        if (muted) {
            std::snprintf(pctBuf, sizeof(pctBuf), "MUT");
        } else if (vol >= 0) {
            std::snprintf(pctBuf, sizeof(pctBuf), "%3d%%", static_cast<int>(vol));
        } else {
            std::snprintf(pctBuf, sizeof(pctBuf), " --");
        }
        const uint16_t pctColor =
            muted ? theme::kAmberBright
                  : (selected ? theme::kGreenBright : theme::kGreenMid);
        canvas.setTextDatum(middle_right);
        canvas.setTextColor(pctColor, rowBg);
        canvas.drawString(pctBuf, 229, ry + 8);
    }

    // Subtle scroll indicators when > 4 channels
    if (totalChannels > kVisibleRows) {
        canvas.setTextDatum(top_right);
        if (mix.scrollOffset > 0) {
            canvas.setTextColor(theme::kGreenMid, theme::kBg);
            canvas.drawString("^", 234, 31);
        }
        if (mix.scrollOffset + kVisibleRows < totalChannels) {
            canvas.setTextColor(theme::kGreenMid, theme::kBg);
            canvas.drawString("v", 234, 95);
        }
    }

    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenDim, theme::kBg);
    canvas.drawString(";/./A/D:SEL Q/W:VOL M:MUTE F:PIN", 5, 107);
}

void drawMacrosScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs) {
    const MacrosDeckState& deck = state.companion.macros;

    if (!state.companion.connected || deck.pageCount == 0) {
        drawModeHeader(canvas,
                       "MACRO DECK",
                       state.companion.connected ? "NO CONFIG" : "COMP:OFFLINE",
                       theme::kAmberBright);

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

        canvas.fillRect(4, 86, 232, 18, theme::kPanelBg);
        canvas.drawRect(4, 86, 232, 18, theme::kAmberMid);
        canvas.setTextDatum(middle_center);
        canvas.setTextColor(theme::kAmberBright, theme::kPanelBg);
        canvas.drawString(state.companion.connected
                              ? "EMPTY config/macros.json"
                              : "CONNECT COMPANION FOR MACROS",
                          120,
                          95);

        canvas.setTextDatum(top_left);
        canvas.setTextColor(theme::kGreenDim, theme::kBg);
        canvas.drawString("LOCAL ACTIONS ONLY | ESC:MEDIA", 5, 107);
        return;
    }

    const uint8_t pageIdx =
        (deck.currentPage < deck.pageCount) ? deck.currentPage : 0;
    const MacroPage& page = deck.pages[pageIdx];

    char titleBuf[24];
    std::snprintf(titleBuf, sizeof(titleBuf), "MACROS:%s", page.name);
    char pgBuf[16];
    std::snprintf(pgBuf,
                  sizeof(pgBuf),
                  "PG %u/%u",
                  static_cast<unsigned>(pageIdx + 1),
                  static_cast<unsigned>(deck.pageCount));
    drawModeHeader(canvas, titleBuf, pgBuf, theme::kGreenBright);

    static const char* kSlotKeys[6] = {"Q", "W", "E", "A", "S", "D"};
    const bool flashActive = (deck.flashSlot >= 0) && (nowMs < deck.flashUntilMs);

    for (int slot = 0; slot < 6; ++slot) {
        const int row = slot / 3;
        const int col = slot % 3;
        const int16_t px = 4 + col * 79;
        const int16_t py = 31 + row * 34;  // 30px height + 4px gap -> ends at 95px
        const bool hasItem = (slot < page.itemCount);
        const bool active = flashActive && (deck.flashSlot == slot);

        const uint16_t accent =
            (active && !deck.lastAckOk && (nowMs - deck.lastAckMs) < 500)
                ? theme::kAmberBright
                : theme::kGreenBright;
        const uint16_t bg = active ? accent : theme::kPanelBg;
        const uint16_t border = active ? accent : (hasItem ? theme::kGreenMid : theme::kGreenFaint);

        canvas.fillRect(px, py, 74, 30, bg);
        canvas.drawRect(px, py, 74, 30, border);

        // Keycap badge top-left
        canvas.setTextDatum(top_left);
        canvas.setTextColor(active ? theme::kDarkText : (hasItem ? theme::kAmberBright : theme::kGreenFaint), bg);
        char cap[6];
        std::snprintf(cap, sizeof(cap), "[%s]", kSlotKeys[slot]);
        canvas.drawString(cap, px + 3, py + 3);

        // Macro label centered in lower half
        canvas.setTextDatum(middle_center);
        if (hasItem) {
            char lbl[12];
            std::snprintf(lbl, sizeof(lbl), "%.10s", page.items[slot].label);
            canvas.setTextColor(active ? theme::kDarkText : theme::kGreenBright, bg);
            canvas.drawString(lbl, px + 37, py + 20);
        } else {
            canvas.setTextColor(theme::kGreenFaint, bg);
            canvas.drawString("---", px + 37, py + 20);
        }
    }

    // Bottom status / ack feedback line
    canvas.setTextDatum(top_left);
    if (deck.lastAckMsg[0] != '\0' && (nowMs - deck.lastAckMs) < 3000) {
        char ackBuf[36];
        std::snprintf(ackBuf,
                      sizeof(ackBuf),
                      "%s: %s",
                      deck.lastAckOk ? "EXEC OK" : "EXEC ERR",
                      deck.lastAckMsg);
        canvas.setTextColor(deck.lastAckOk ? theme::kGreenBright : theme::kAmberBright, theme::kBg);
        canvas.drawString(ackBuf, 5, 103);
    } else {
        canvas.setTextColor(theme::kGreenDim, theme::kBg);
        canvas.drawString("QWE/ASD:RUN  [/]/SPC:PG  R:SYNC", 5, 103);
    }
}

namespace {

void formatNetRate(char* out, size_t outSize, int32_t kbps) {
    if (kbps < 0) {
        std::snprintf(out, outSize, "N/A");
    } else if (kbps >= 1024) {
        std::snprintf(out, outSize, "%.1fM", static_cast<double>(kbps) / 1024.0);
    } else {
        std::snprintf(out, outSize, "%ldK", static_cast<long>(kbps));
    }
}

void drawGaugeRow(M5Canvas& canvas,
                  int16_t y,
                  const char* label,
                  int8_t pct,
                  const char* rightExtra) {
    canvas.setTextDatum(middle_left);
    canvas.setTextColor(theme::kGreenMid, theme::kBg);
    canvas.drawString(label, 6, y + 4);

    uint8_t segs = 0;
    uint16_t barColor = theme::kGreenBright;
    if (pct >= 0) {
        segs = static_cast<uint8_t>((static_cast<int>(pct) * 14 + 50) / 100);
        if (segs > 14) segs = 14;
        if (pct >= 90) {
            barColor = theme::kAlertRed;
        } else if (pct >= 75) {
            barColor = theme::kAmberBright;
        }
    }
    drawSegmentedBar(canvas, 32, y, 14, segs, 6, 8, 2, barColor, theme::kGreenFaint);

    char valBuf[16];
    if (pct >= 0) {
        if (rightExtra && rightExtra[0] != '\0') {
            std::snprintf(valBuf, sizeof(valBuf), "%3d%% %s", static_cast<int>(pct), rightExtra);
        } else {
            std::snprintf(valBuf, sizeof(valBuf), "%3d%%", static_cast<int>(pct));
        }
        canvas.setTextColor(barColor, theme::kBg);
    } else {
        std::snprintf(valBuf, sizeof(valBuf), " N/A");
        canvas.setTextColor(theme::kGreenDim, theme::kBg);
    }
    canvas.setTextDatum(middle_right);
    canvas.drawString(valBuf, 234, y + 4);
}

}  // namespace

void drawSystemScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs) {
    (void)nowMs;
    const SystemTelemetry& sys = state.companion.sys;

    if (!state.companion.connected || !sys.valid) {
        canvas.fillRect(4, 20, 232, 37, theme::kPanelBg);
        canvas.drawRect(4, 20, 232, 37, theme::kAmberDim);

        canvas.setTextDatum(top_left);
        canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
        canvas.drawString("PC TELEMETRY", 8, 23);
        canvas.setTextDatum(top_right);
        canvas.setTextColor(theme::kAmberBright, theme::kPanelBg);
        canvas.drawString("OFFLINE", 232, 23);

        canvas.setTextDatum(top_left);
        canvas.setTextColor(theme::kGreenDim, theme::kPanelBg);
        canvas.drawString("CPU: N/A", 8, 35);
        canvas.drawString("GPU: N/A", 124, 35);
        canvas.drawString("RAM: N/A", 8, 45);
        canvas.drawString("NET: N/A", 124, 45);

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

        const uint8_t brtPct = static_cast<uint8_t>((static_cast<uint16_t>(state.device.brightness) * 100U) / 255U);
        canvas.setTextDatum(top_right);
        canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
        std::snprintf(buf, sizeof(buf), "BRT:%u%%", static_cast<unsigned>(brtPct));
        canvas.drawString(buf, 232, 86);

        const uint32_t up = state.device.uptimeSec;
        const uint32_t hrs = up / 3600UL;
        const uint32_t mins = (up % 3600UL) / 60UL;
        const uint32_t secs = up % 60UL;

        canvas.setTextDatum(top_left);

        const bool activeOk =
            (state.activeTransport == TransportType::BleHid)
                ? (state.device.bleState == BleConnectionState::Connected)
                : state.device.usbMounted;
        canvas.setTextColor(activeOk ? theme::kGreenBright : theme::kAmberBright, theme::kPanelBg);
        std::snprintf(buf,
                      sizeof(buf),
                      "TX:%s BLE:%s(B%u) PC:%s",
                      transportName(state.activeTransport),
                      bleStateLabel(state.device.bleState),
                      static_cast<unsigned>(state.device.bleBondCount),
                      state.companion.connected ? "OK" : "--");
        canvas.drawString(buf, 8, 96);

        canvas.setTextDatum(top_right);
        canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
        std::snprintf(buf,
                      sizeof(buf),
                      "%02lu:%02lu",
                      static_cast<unsigned long>(hrs * 60UL + mins),
                      static_cast<unsigned long>(secs));
        canvas.drawString(buf, 232, 96);
        return;
    }

    if (sys.subpage == 0) {
        // Subpage 1/2: Compact Live System Telemetry Gauges
        drawModeHeader(canvas, "SYSTEM MONITOR", "1/2 LIVE", theme::kGreenBright);

        char ramExtra[12];
        if (sys.ramTotalGb > 0.1f) {
            std::snprintf(ramExtra, sizeof(ramExtra), "%.0f/%.0fG", sys.ramUsedGb, sys.ramTotalGb);
        } else {
            ramExtra[0] = '\0';
        }
        char diskExtra[12];
        if (sys.diskFreeGb >= 0) {
            std::snprintf(diskExtra, sizeof(diskExtra), "%ldGf", static_cast<long>(sys.diskFreeGb));
        } else {
            diskExtra[0] = '\0';
        }
        char gpuExtra[10];
        if (sys.gpuTempC >= 0) {
            std::snprintf(gpuExtra, sizeof(gpuExtra), "%dC", static_cast<int>(sys.gpuTempC));
        } else {
            gpuExtra[0] = '\0';
        }
        char cpuExtra[10];
        if (sys.cpuTempC >= 0) {
            std::snprintf(cpuExtra, sizeof(cpuExtra), "%dC", static_cast<int>(sys.cpuTempC));
        } else {
            cpuExtra[0] = '\0';
        }

        drawGaugeRow(canvas, 30, "CPU", sys.cpuPct, cpuExtra);
        drawGaugeRow(canvas, 41, "GPU", sys.gpuPct, gpuExtra);
        drawGaugeRow(canvas, 52, "RAM", sys.ramPct, ramExtra);
        drawGaugeRow(canvas, 63, "DSK", sys.diskPct, diskExtra);

        canvas.fillRect(4, 75, 232, 29, theme::kPanelBg);
        canvas.drawRect(4, 75, 232, 29, theme::kGreenDim);

        char rxStr[10], txStr[10], line[44];
        formatNetRate(rxStr, sizeof(rxStr), sys.netRxKbps);
        formatNetRate(txStr, sizeof(txStr), sys.netTxKbps);

        canvas.setTextDatum(top_left);
        canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
        std::snprintf(line, sizeof(line), "NET D:%s U:%s", rxStr, txStr);
        canvas.drawString(line, 8, 79);

        if (sys.uptimeSec >= 0) {
            const uint32_t upH = static_cast<uint32_t>(sys.uptimeSec) / 3600UL;
            const uint32_t upM = (static_cast<uint32_t>(sys.uptimeSec) % 3600UL) / 60UL;
            std::snprintf(line,
                          sizeof(line),
                          "UP %luh%02lum",
                          static_cast<unsigned long>(upH),
                          static_cast<unsigned long>(upM));
        } else {
            std::snprintf(line, sizeof(line), "UP N/A");
        }
        canvas.setTextDatum(top_right);
        canvas.setTextColor(theme::kGreenBright, theme::kPanelBg);
        canvas.drawString(line, 232, 79);

        char ctStr[8], gtStr[8];
        if (sys.cpuTempC >= 0) std::snprintf(ctStr, sizeof(ctStr), "%dC", static_cast<int>(sys.cpuTempC));
        else std::snprintf(ctStr, sizeof(ctStr), "N/A");
        if (sys.gpuTempC >= 0) std::snprintf(gtStr, sizeof(gtStr), "%dC", static_cast<int>(sys.gpuTempC));
        else std::snprintf(gtStr, sizeof(gtStr), "N/A");

        canvas.setTextDatum(top_left);
        canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
        std::snprintf(line, sizeof(line), "TMP CPU:%s  GPU:%s", ctStr, gtStr);
        canvas.drawString(line, 8, 91);

        canvas.setTextDatum(top_left);
        canvas.setTextColor(theme::kGreenDim, theme::kBg);
        canvas.drawString("A/D/SPC:PROCS+HW  Q/W/M:VOL", 5, 107);
        return;
    }

    // Subpage 2/2: Top Processes + Live Cardputer Hardware Diagnostics
    drawModeHeader(canvas, "TOP PROCS + HW", "2/2 LIVE", theme::kGreenBright);

    canvas.fillRect(4, 30, 232, 46, theme::kPanelBg);
    canvas.drawRect(4, 30, 232, 46, theme::kGreenDim);

    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kAmberBright, theme::kPanelBg);
    canvas.drawString("PROCESS", 8, 32);
    canvas.setTextDatum(top_right);
    canvas.drawString("CPU", 164, 32);
    canvas.drawString("MEM", 232, 32);

    if (sys.topCount == 0) {
        canvas.setTextDatum(middle_center);
        canvas.setTextColor(theme::kGreenDim, theme::kPanelBg);
        canvas.drawString("NO PROCESS DATA", 120, 56);
    } else {
        for (uint8_t i = 0; i < sys.topCount && i < kMaxTopProcesses; ++i) {
            const int16_t ry = 42 + static_cast<int16_t>(i) * 8;
            const TopProcessEntry& p = sys.top[i];
            canvas.setTextDatum(top_left);
            canvas.setTextColor(i == 0 ? theme::kGreenBright : theme::kGreenMid, theme::kPanelBg);
            char nameBuf[14];
            std::snprintf(nameBuf, sizeof(nameBuf), "%.12s", p.name);
            canvas.drawString(nameBuf, 8, ry);

            char numBuf[12];
            canvas.setTextDatum(top_right);
            std::snprintf(numBuf, sizeof(numBuf), "%2u%%", static_cast<unsigned>(p.cpuPct));
            canvas.drawString(numBuf, 164, ry);

            std::snprintf(numBuf, sizeof(numBuf), "%uM", static_cast<unsigned>(p.memMb));
            canvas.drawString(numBuf, 232, ry);
        }
    }

    canvas.fillRect(4, 79, 232, 25, theme::kPanelBg);
    canvas.drawRect(4, 79, 232, 25, theme::kGreenMid);

    char hwBuf[44];
    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenBright, theme::kPanelBg);
    std::snprintf(hwBuf, sizeof(hwBuf), "%s v%s", state.device.boardName, CARDDECK_VERSION);
    canvas.drawString(hwBuf, 8, 82);

    canvas.setTextDatum(top_right);
    canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
    if (state.device.batteryPercent >= 0) {
        std::snprintf(hwBuf,
                      sizeof(hwBuf),
                      "BAT:%d%%(%dmV)",
                      static_cast<int>(state.device.batteryPercent),
                      static_cast<int>(state.device.batteryMv));
    } else {
        std::snprintf(hwBuf, sizeof(hwBuf), "BAT:N/A");
    }
    canvas.drawString(hwBuf, 232, 82);

    const uint8_t brtPct = static_cast<uint8_t>((static_cast<uint16_t>(state.device.brightness) * 100U) / 255U);
    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenMid, theme::kPanelBg);
    std::snprintf(hwBuf,
                  sizeof(hwBuf),
                  "TX:%s BLE:%s(B%u) BRT:%u%%",
                  transportName(state.activeTransport),
                  bleStateLabel(state.device.bleState),
                  static_cast<unsigned>(state.device.bleBondCount),
                  static_cast<unsigned>(brtPct));
    canvas.drawString(hwBuf, 8, 93);

    canvas.setTextDatum(top_left);
    canvas.setTextColor(theme::kGreenDim, theme::kBg);
    canvas.drawString("A/D/SPC:OVERVIEW  Q/W/M:VOL", 5, 107);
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
