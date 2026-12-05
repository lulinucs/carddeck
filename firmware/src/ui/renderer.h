#pragma once

#include <M5GFX.h>
#include "core/app_state.h"

namespace carddeck {
namespace ui {

class Renderer {
public:
    void begin();
    void render(const AppState& state, uint32_t nowMs);
    void showBootSplash(const char* boardName);

private:
    void drawTopBar(const AppState& state, uint32_t nowMs);
    void drawNavBar(const AppState& state);
    void drawBatteryIcon(int16_t x, int16_t y, int8_t percent);

    M5Canvas canvas_;
    bool ready_ = false;
};

}  // namespace ui
}  // namespace carddeck
