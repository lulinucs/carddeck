#include "hardware/keyboard.h"

#include <M5Cardputer.h>
#include "core/config.h"

namespace carddeck {

namespace {
bool isModifierCode(uint8_t code) {
    return code == KEY_FN || code == KEY_OPT || code == KEY_LEFT_CTRL ||
           code == KEY_LEFT_SHIFT || code == KEY_LEFT_ALT;
}
}  // namespace

void KeyboardController::reset() {
    for (uint8_t i = 0; i < kKeyCount; ++i) {
        slots_[i] = KeySlot{};
    }
    fnHeld_ = false;
}

uint8_t KeyboardController::poll(uint32_t nowMs,
                                 InputEvent* outEvents,
                                 uint8_t maxEvents,
                                 bool& anyPhysicalPress) {
    anyPhysicalPress = false;
    uint8_t eventCount = 0;

    bool rawMatrix[kKeyCount] = {false};
    const auto& pressedCoords = M5Cardputer.Keyboard.keyList();
    for (const auto& pt : pressedCoords) {
        if (pt.y >= 0 && pt.y < kRows && pt.x >= 0 && pt.x < kCols) {
            rawMatrix[pt.y * kCols + pt.x] = true;
        }
    }

    // Pass 1: debounce all keys and update modifier state (especially Fn) first,
    // so Fn+key combos resolve reliably regardless of matrix scan order.
    bool nextFnHeld = false;
    bool newlyPressed[kKeyCount] = {false};
    bool newlyReleased[kKeyCount] = {false};

    for (uint8_t i = 0; i < kKeyCount; ++i) {
        KeySlot& slot = slots_[i];
        const bool raw = rawMatrix[i];

        if (raw != slot.rawDown) {
            slot.rawDown = raw;
            slot.rawChangeMs = nowMs;
        }

        if (slot.stableDown != slot.rawDown &&
            (nowMs - slot.rawChangeMs) >= kKeyDebounceMs) {
            slot.stableDown = slot.rawDown;
            if (slot.stableDown) {
                slot.pressedMs = nowMs;
                slot.lastRepeatMs = nowMs;
                newlyPressed[i] = true;
                anyPhysicalPress = true;
            } else {
                newlyReleased[i] = true;
            }
        }

        const uint8_t y = i / kCols;
        const uint8_t x = i % kCols;
        const uint8_t baseCode = static_cast<uint8_t>(_key_value_map[y][x].value_first);
        if (baseCode == KEY_FN && slot.stableDown) {
            nextFnHeld = true;
        }
    }

    fnHeld_ = nextFnHeld;

    // Pass 2: emit Press, Repeat, and Release events for non-modifier keys.
    for (uint8_t i = 0; i < kKeyCount; ++i) {
        const uint8_t y = i / kCols;
        const uint8_t x = i % kCols;
        const uint8_t baseCode = static_cast<uint8_t>(_key_value_map[y][x].value_first);

        if (isModifierCode(baseCode)) {
            continue;
        }

        KeySlot& slot = slots_[i];

        if (newlyPressed[i]) {
            const Action action = mapKeyToAction(baseCode, fnHeld_);
            slot.latchedAction = action;
            if (eventCount < maxEvents) {
                outEvents[eventCount++] = InputEvent{
                    action,
                    KeyEventType::Pressed,
                    baseCode,
                    fnHeld_,
                };
            }
        } else if (newlyReleased[i]) {
            const Action releasedAction = slot.latchedAction;
            slot.latchedAction = Action::None;
            if (releasedAction != Action::None && eventCount < maxEvents) {
                outEvents[eventCount++] = InputEvent{
                    releasedAction,
                    KeyEventType::Released,
                    baseCode,
                    fnHeld_,
                };
            }
        } else if (slot.stableDown && isActionRepeatable(slot.latchedAction)) {
            const uint32_t heldMs = nowMs - slot.pressedMs;
            if (heldMs >= kKeyRepeatDelayMs &&
                (nowMs - slot.lastRepeatMs) >= kKeyRepeatIntervalMs) {
                slot.lastRepeatMs = nowMs;
                if (eventCount < maxEvents) {
                    outEvents[eventCount++] = InputEvent{
                        slot.latchedAction,
                        KeyEventType::Repeated,
                        baseCode,
                        fnHeld_,
                    };
                }
            }
        }
    }

    return eventCount;
}

}  // namespace carddeck
