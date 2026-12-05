#pragma once

#include <cstdint>
#include "comms/transport.h"

namespace carddeck {

// Isolated USB HID + CDC facade.
// Intentionally kept free of M5Cardputer.h to prevent keycode macro collisions.
class UsbHidTransport {
public:
    void begin();
    bool isMounted() const;
    bool isCdcConnected() const;

    bool sendMediaCommand(MediaCommand cmd);

    // Ready for Phase 4 local HID keyboard shortcuts
    bool sendKeyCombo(uint8_t modifiers, uint8_t key);
};

}  // namespace carddeck
