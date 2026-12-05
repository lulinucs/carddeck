#pragma once

#include <cstdint>
#include "comms/transport.h"

namespace carddeck {

struct PersistedConfig {
    TransportType transport = TransportType::UsbHid;
    uint8_t brightness = 180;
};

class ConfigStorage {
public:
    bool load(PersistedConfig& out);
    bool saveTransport(TransportType transport);
    bool saveBrightness(uint8_t brightness);
};

}  // namespace carddeck
