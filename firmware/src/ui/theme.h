#pragma once

#include <cstdint>

namespace carddeck {
namespace theme {

constexpr uint16_t rgb565(uint8_t r, uint8_t g, uint8_t b) {
    return static_cast<uint16_t>(((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3));
}

// Retro CRT phosphor green + vintage amber palette
constexpr uint16_t kBg           = rgb565(5, 8, 6);
constexpr uint16_t kPanelBg      = rgb565(10, 19, 13);
constexpr uint16_t kBarBg        = rgb565(8, 15, 10);
constexpr uint16_t kDarkText     = rgb565(4, 8, 5);

constexpr uint16_t kGreenBright  = rgb565(56, 255, 128);
constexpr uint16_t kGreenMid     = rgb565(28, 178, 86);
constexpr uint16_t kGreenDim     = rgb565(20, 82, 44);
constexpr uint16_t kGreenFaint   = rgb565(13, 38, 22);

constexpr uint16_t kAmberBright  = rgb565(255, 184, 28);
constexpr uint16_t kAmberMid     = rgb565(196, 132, 16);
constexpr uint16_t kAmberDim     = rgb565(92, 60, 8);

constexpr uint16_t kAlertRed     = rgb565(255, 88, 56);

// Layout bands (240 x 135)
constexpr int16_t kTopBarH       = 16;
constexpr int16_t kContentTop    = 17;
constexpr int16_t kNavBarTop     = 118;
constexpr int16_t kNavBarH       = 17;

}  // namespace theme
}  // namespace carddeck
