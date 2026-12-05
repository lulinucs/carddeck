#pragma once

#include <cstdint>

namespace carddeck {

#ifndef CARDDECK_VERSION
#define CARDDECK_VERSION "0.1.0"
#endif

// Display geometry (M5Stack Cardputer native landscape)
constexpr int16_t kScreenWidth = 240;
constexpr int16_t kScreenHeight = 135;

// Keyboard debounce & repeat timing (milliseconds)
constexpr uint32_t kKeyDebounceMs = 25;
constexpr uint32_t kKeyRepeatDelayMs = 320;
constexpr uint32_t kKeyRepeatIntervalMs = 85;

// Visual feedback & UI refresh timing (milliseconds)
constexpr uint32_t kKeyFlashDurationMs = 170;
constexpr uint32_t kMeterDecayDurationMs = 650;
constexpr uint32_t kToastDurationMs = 2200;
constexpr uint32_t kStatusPollIntervalMs = 1000;
constexpr uint32_t kAnimFrameIntervalMs = 45;

// Power / Backlight management
constexpr uint8_t kBrightnessMin = 15;
constexpr uint8_t kBrightnessMax = 255;
constexpr uint8_t kBrightnessDefault = 180;
constexpr uint8_t kBrightnessStep = 30;
constexpr uint8_t kBrightnessDimLevel = 35;

constexpr uint32_t kDimTimeoutMs = 90UL * 1000UL;     // 90 seconds
constexpr uint32_t kSleepTimeoutMs = 300UL * 1000UL;  // 5 minutes

// USB HID Consumer Control tap pulse duration
constexpr uint32_t kHidTapHoldMs = 12;

}  // namespace carddeck
