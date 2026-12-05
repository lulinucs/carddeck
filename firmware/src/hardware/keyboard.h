#pragma once

#include <cstdint>
#include "hardware/keymap.h"

namespace carddeck {

enum class KeyEventType : uint8_t {
    Pressed = 0,
    Repeated = 1,
    Released = 2,
};

struct InputEvent {
    Action action;
    KeyEventType type;
    uint8_t baseKeyCode;
    bool fnHeld;

    InputEvent()
        : action(Action::None),
          type(KeyEventType::Pressed),
          baseKeyCode(0),
          fnHeld(false) {}

    InputEvent(Action a, KeyEventType t, uint8_t code, bool fn)
        : action(a), type(t), baseKeyCode(code), fnHeld(fn) {}
};

class KeyboardController {
public:
    static constexpr uint8_t kRows = 4;
    static constexpr uint8_t kCols = 14;
    static constexpr uint8_t kKeyCount = kRows * kCols;
    static constexpr uint8_t kMaxEventsPerPoll = 16;

    void reset();

    // Scans M5Cardputer.Keyboard.keyList(), applies per-key debounce,
    // edge detection and controlled repeat, and fills outEvents.
    // Returns number of events written and sets anyPhysicalPress when a
    // non-modifier or modifier key transitions to pressed (used for wake).
    uint8_t poll(uint32_t nowMs,
                 InputEvent* outEvents,
                 uint8_t maxEvents,
                 bool& anyPhysicalPress);

    bool isFnHeld() const { return fnHeld_; }

private:
    struct KeySlot {
        bool rawDown = false;
        bool stableDown = false;
        uint32_t rawChangeMs = 0;
        uint32_t pressedMs = 0;
        uint32_t lastRepeatMs = 0;
        Action latchedAction = Action::None;
    };

    KeySlot slots_[kKeyCount];
    bool fnHeld_ = false;
};

}  // namespace carddeck
