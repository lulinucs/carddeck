#pragma once

#include <cstdint>
#include "core/app_state.h"

namespace carddeck {

class BoardHardware {
public:
    void begin(DeviceStatus& status);
    void update();

    void pollStatus(DeviceStatus& status, uint32_t nowMs);
    bool wasSideButtonClicked() const;

    void setBrightness(DeviceStatus& status, uint8_t level);
    void adjustBrightness(DeviceStatus& status, int16_t delta);

    // Power management for desk usage (dim -> sleep -> instant wake)
    void updatePowerState(DeviceStatus& status, uint32_t nowMs, uint32_t lastInputMs);
    // Returns true if the screen was dimmed/asleep and has now been woken.
    bool wakeIfNeeded(DeviceStatus& status);
};

}  // namespace carddeck
