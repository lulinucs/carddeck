#include "ui/renderer.h"

#include <M5Cardputer.h>
#include <cstdio>
#include "core/config.h"
#include "ui/screens.h"
#include "ui/theme.h"

namespace carddeck {
namespace ui {

void Renderer::begin() {
    canvas_.setColorDepth(16);
    ready_ = canvas_.createSprite(kScreenWidth, kScreenHeight);
    if (ready_) {
        canvas_.setFont(&fonts::Font0);
        canvas_.setTextSize(1);
        canvas_.setTextWrap(false);
    }
}

void Renderer::showBootSplash(const char* boardName) {
    if (!ready_) {
        return;
    }

    canvas_.fillScreen(theme::kBg);
    canvas_.drawRect(4, 4, kScreenWidth - 8, kScreenHeight - 8, theme::kGreenDim);
    canvas_.drawRect(6, 6, kScreenWidth - 12, kScreenHeight - 12, theme::kGreenFaint);

    canvas_.setTextDatum(middle_center);
    canvas_.setTextSize(2);
    canvas_.setTextColor(theme::kGreenBright, theme::kBg);
    canvas_.drawString("CARDDECK", kScreenWidth / 2, 42);

    canvas_.setTextSize(1);
    canvas_.setTextColor(theme::kAmberBright, theme::kBg);
    canvas_.drawString("MACROS + SYS // PHASE 4", kScreenWidth / 2, 64);

    drawSegmentedBar(canvas_, 52, 78, 17, 17, 6, 8, 2, theme::kGreenMid, theme::kGreenFaint);

    char hwLine[40];
    std::snprintf(hwLine, sizeof(hwLine), "%s | v%s | HID + CDC", boardName, CARDDECK_VERSION);
    canvas_.setTextColor(theme::kGreenMid, theme::kBg);
    canvas_.drawString(hwLine, kScreenWidth / 2, 102);

    canvas_.pushSprite(&M5Cardputer.Display, 0, 0);
}

void Renderer::render(const AppState& state, uint32_t nowMs) {
    if (!ready_ || state.device.powerState == DisplayPowerState::Asleep) {
        return;
    }

    canvas_.fillScreen(theme::kBg);
    canvas_.setFont(&fonts::Font0);
    canvas_.setTextSize(1);

    drawTopBar(state, nowMs);

    switch (state.mode) {
        case AppMode::Media:  drawMediaScreen(canvas_, state, nowMs);  break;
        case AppMode::Mixer:  drawMixerScreen(canvas_, state, nowMs);  break;
        case AppMode::Macros: drawMacrosScreen(canvas_, state, nowMs); break;
        case AppMode::System: drawSystemScreen(canvas_, state, nowMs); break;
        case AppMode::Hermes: drawHermesScreen(canvas_, state, nowMs); break;
        default:              drawMediaScreen(canvas_, state, nowMs);  break;
    }

    drawNavBar(state);

    canvas_.pushSprite(&M5Cardputer.Display, 0, 0);
}

void Renderer::drawTopBar(const AppState& state, uint32_t nowMs) {
    canvas_.fillRect(0, 0, kScreenWidth, theme::kTopBarH, theme::kBarBg);
    canvas_.drawFastHLine(0, theme::kTopBarH, kScreenWidth, theme::kGreenDim);

    // Brand tag
    canvas_.setTextDatum(middle_left);
    canvas_.setTextColor(theme::kGreenBright, theme::kBarBg);
    canvas_.drawString("CARDDECK", 4, 8);

    // Active transport badge (explicit USB vs BLE selection)
    bool linkReady = false;
    const char* badgeLabel = "USB:--";
    if (state.activeTransport == TransportType::BleHid) {
        linkReady = (state.device.bleState == BleConnectionState::Connected);
        badgeLabel = linkReady ? "BLE:OK" : "BLE:PR";
    } else {
        linkReady = state.device.usbMounted;
        badgeLabel = linkReady ? "USB:OK" : "USB:--";
    }
    const uint16_t badgeBorder = linkReady ? theme::kGreenMid : theme::kAmberBright;
    const uint16_t badgeText = linkReady ? theme::kGreenBright : theme::kAmberBright;
    canvas_.fillRect(58, 2, 46, 12, theme::kPanelBg);
    canvas_.drawRect(58, 2, 46, 12, badgeBorder);
    canvas_.setTextDatum(middle_center);
    canvas_.setTextColor(badgeText, theme::kPanelBg);
    canvas_.drawString(badgeLabel, 81, 8);

    // Toast, Fn badge, or live Companion badge in center slot
    if (state.fnHeld) {
        canvas_.fillRect(108, 2, 22, 12, theme::kAmberBright);
        canvas_.setTextDatum(middle_center);
        canvas_.setTextColor(theme::kDarkText, theme::kAmberBright);
        canvas_.drawString("FN", 119, 8);
    } else if (state.toastText[0] != '\0' && nowMs < state.toastUntilMs) {
        const uint16_t tc = state.toastAmber ? theme::kAmberBright : theme::kGreenBright;
        canvas_.setTextDatum(middle_left);
        canvas_.setTextColor(tc, theme::kBarBg);
        canvas_.drawString(state.toastText, 108, 8);
    } else if (state.companion.connected) {
        canvas_.fillRect(108, 2, 42, 12, theme::kPanelBg);
        canvas_.drawRect(108, 2, 42, 12, theme::kGreenMid);
        canvas_.setTextDatum(middle_center);
        canvas_.setTextColor(theme::kGreenBright, theme::kPanelBg);
        canvas_.drawString("PC:OK", 129, 8);
    }

    // Battery icon + percentage on right
    drawBatteryIcon(186, 3, state.device.batteryPercent);
    char batBuf[8];
    if (state.device.batteryPercent >= 0) {
        std::snprintf(batBuf, sizeof(batBuf), "%3d%%", static_cast<int>(state.device.batteryPercent));
    } else {
        std::snprintf(batBuf, sizeof(batBuf), " --%%");
    }
    const uint16_t batColor =
        (state.device.batteryPercent >= 0 && state.device.batteryPercent <= 15)
            ? theme::kAlertRed
            : ((state.device.batteryPercent >= 0 && state.device.batteryPercent <= 30)
                   ? theme::kAmberBright
                   : theme::kGreenBright);
    canvas_.setTextDatum(middle_right);
    canvas_.setTextColor(batColor, theme::kBarBg);
    canvas_.drawString(batBuf, kScreenWidth - 4, 8);
}

void Renderer::drawBatteryIcon(int16_t x, int16_t y, int8_t percent) {
    const uint16_t color =
        (percent >= 0 && percent <= 15)
            ? theme::kAlertRed
            : ((percent >= 0 && percent <= 30) ? theme::kAmberBright : theme::kGreenMid);

    canvas_.drawRect(x, y, 18, 10, color);
    canvas_.fillRect(x + 18, y + 3, 2, 4, color);

    int bars = 0;
    if (percent > 0) {
        bars = (percent + 24) / 25;  // 1..4 bars
        if (bars > 4) bars = 4;
    }
    for (int i = 0; i < 4; ++i) {
        const int16_t bx = x + 2 + i * 4;
        canvas_.fillRect(bx, y + 2, 3, 6, i < bars ? color : theme::kGreenFaint);
    }
}

void Renderer::drawNavBar(const AppState& state) {
    canvas_.drawFastHLine(0, theme::kNavBarTop - 1, kScreenWidth, theme::kGreenDim);

    if (state.fnHeld) {
        canvas_.fillRect(0, theme::kNavBarTop, kScreenWidth, theme::kNavBarH, theme::kAmberDim);
        canvas_.setTextDatum(middle_center);
        canvas_.setTextColor(theme::kAmberBright, theme::kAmberDim);
        canvas_.drawString("FN:[T]USB/BLE [X]UNPAIR [-/=]BRT", kScreenWidth / 2, theme::kNavBarTop + 8);
        return;
    }

    const int16_t tabW = kScreenWidth / static_cast<int16_t>(AppMode::Count);  // 48px
    for (uint8_t i = 0; i < static_cast<uint8_t>(AppMode::Count); ++i) {
        const AppMode m = static_cast<AppMode>(i);
        const bool active = (state.mode == m);
        const int16_t tx = static_cast<int16_t>(i) * tabW;

        const uint16_t bg = active ? theme::kGreenBright : theme::kBarBg;
        const uint16_t fg = active ? theme::kDarkText : theme::kGreenMid;

        canvas_.fillRect(tx, theme::kNavBarTop, tabW, theme::kNavBarH, bg);
        if (!active && i > 0) {
            canvas_.drawFastVLine(tx, theme::kNavBarTop + 2, theme::kNavBarH - 4, theme::kGreenFaint);
        }

        canvas_.setTextDatum(middle_center);
        canvas_.setTextColor(fg, bg);
        canvas_.drawString(appModeTabLabel(m), tx + tabW / 2, theme::kNavBarTop + 8);
    }
}

}  // namespace ui
}  // namespace carddeck
