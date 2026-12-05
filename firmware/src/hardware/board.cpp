#include "hardware/board.h"

#include <M5Cardputer.h>
#include "core/config.h"

namespace carddeck {

namespace {
const char* detectBoardName(m5::board_t board) {
    switch (board) {
        case m5::board_t::board_M5Cardputer:    return "M5Cardputer";
        case m5::board_t::board_M5CardputerADV: return "M5Cardputer-ADV";
        case m5::board_t::board_M5StampS3:      return "M5StampS3";
        default:                                return "ESP32-S3";
    }
}
}  // namespace

void BoardHardware::begin(DeviceStatus& status) {
    auto cfg = M5.config();
    cfg.internal_spk = false;  // Keep speaker quiet unless explicitly used
    cfg.internal_mic = false;
    M5Cardputer.begin(cfg, true);

    // M5GFX 0.3.x already configures rotation_offset=1 on Cardputer/Cardputer-ADV,
    // so rotation 0 is native landscape (240x135). Fallback to 1 only if portrait.
    M5Cardputer.Display.setRotation(0);
    if (M5Cardputer.Display.width() < M5Cardputer.Display.height()) {
        M5Cardputer.Display.setRotation(1);
    }
    M5Cardputer.Display.setColorDepth(16);

    status.boardName = detectBoardName(M5.getBoard());
    status.brightness = kBrightnessDefault;
    status.powerState = DisplayPowerState::Active;
    M5Cardputer.Display.setBrightness(status.brightness);

    pollStatus(status, millis());
}

void BoardHardware::update() {
    M5Cardputer.update();
}

void BoardHardware::pollStatus(DeviceStatus& status, uint32_t nowMs) {
    status.batteryPercent = static_cast<int8_t>(M5Cardputer.Power.getBatteryLevel());
    status.batteryMv = static_cast<int16_t>(M5Cardputer.Power.getBatteryVoltage());
    status.uptimeSec = nowMs / 1000UL;
}

bool BoardHardware::wasSideButtonClicked() const {
    return M5Cardputer.BtnA.wasClicked();
}

void BoardHardware::setBrightness(DeviceStatus& status, uint8_t level) {
    if (level < kBrightnessMin) {
        level = kBrightnessMin;
    }
    status.brightness = level;
    if (status.powerState == DisplayPowerState::Active) {
        M5Cardputer.Display.setBrightness(status.brightness);
    }
}

void BoardHardware::adjustBrightness(DeviceStatus& status, int16_t delta) {
    int16_t next = static_cast<int16_t>(status.brightness) + delta;
    if (next < kBrightnessMin) next = kBrightnessMin;
    if (next > kBrightnessMax) next = kBrightnessMax;
    setBrightness(status, static_cast<uint8_t>(next));
}

void BoardHardware::updatePowerState(DeviceStatus& status, uint32_t nowMs, uint32_t lastInputMs) {
    uint32_t idleMs = nowMs - lastInputMs;

    if (idleMs >= kSleepTimeoutMs) {
        if (status.powerState != DisplayPowerState::Asleep) {
            status.powerState = DisplayPowerState::Asleep;
            M5Cardputer.Display.setBrightness(0);
            M5Cardputer.Display.sleep();
        }
    } else if (idleMs >= kDimTimeoutMs) {
        if (status.powerState == DisplayPowerState::Active) {
            status.powerState = DisplayPowerState::Dimmed;
            uint8_t dimVal = (status.brightness < kBrightnessDimLevel)
                                 ? status.brightness
                                 : kBrightnessDimLevel;
            M5Cardputer.Display.setBrightness(dimVal);
        }
    }
}

bool BoardHardware::wakeIfNeeded(DeviceStatus& status) {
    if (status.powerState == DisplayPowerState::Active) {
        return false;
    }
    if (status.powerState == DisplayPowerState::Asleep) {
        M5Cardputer.Display.wakeup();
    }
    status.powerState = DisplayPowerState::Active;
    M5Cardputer.Display.setBrightness(status.brightness);
    return true;
}

}  // namespace carddeck
