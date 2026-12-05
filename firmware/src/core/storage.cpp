#include "core/storage.h"

#include <Preferences.h>
#include "core/config.h"

namespace carddeck {

namespace {
constexpr const char* kPrefsNamespace = "carddeck";
constexpr const char* kKeyTransport = "transport";
constexpr const char* kKeyBrightness = "brightness";
}  // namespace

bool ConfigStorage::load(PersistedConfig& out) {
    Preferences prefs;
    if (!prefs.begin(kPrefsNamespace, true)) {
        out.transport = TransportType::UsbHid;
        out.brightness = kBrightnessDefault;
        return false;
    }

    const uint8_t rawTransport = prefs.getUChar(kKeyTransport, static_cast<uint8_t>(TransportType::UsbHid));
    out.transport = (rawTransport == static_cast<uint8_t>(TransportType::BleHid))
                        ? TransportType::BleHid
                        : TransportType::UsbHid;

    uint8_t brt = prefs.getUChar(kKeyBrightness, kBrightnessDefault);
    if (brt < kBrightnessMin) brt = kBrightnessMin;
    out.brightness = brt;

    prefs.end();
    return true;
}

bool ConfigStorage::saveTransport(TransportType transport) {
    Preferences prefs;
    if (!prefs.begin(kPrefsNamespace, false)) {
        return false;
    }
    const size_t written = prefs.putUChar(kKeyTransport, static_cast<uint8_t>(transport));
    prefs.end();
    return written > 0;
}

bool ConfigStorage::saveBrightness(uint8_t brightness) {
    Preferences prefs;
    if (!prefs.begin(kPrefsNamespace, false)) {
        return false;
    }
    const size_t written = prefs.putUChar(kKeyBrightness, brightness);
    prefs.end();
    return written > 0;
}

}  // namespace carddeck
