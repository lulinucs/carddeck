#pragma once

#include <M5GFX.h>
#include "core/app_state.h"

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
                      uint16_t inactiveColor);

void drawMediaScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs);
void drawMixerScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs);
void drawMacrosScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs);
void drawSystemScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs);
void drawHermesScreen(M5Canvas& canvas, const AppState& state, uint32_t nowMs);

}  // namespace ui
}  // namespace carddeck
