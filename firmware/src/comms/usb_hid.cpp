#include "comms/usb_hid.h"

#include <Arduino.h>
#include "core/config.h"

#if CONFIG_TINYUSB_HID_ENABLED
#include "USB.h"
#include "USBHIDConsumerControl.h"
#include "USBHIDKeyboard.h"

namespace {
// Global instances ensure TinyUSB registers HID descriptors BEFORE app_main()
// calls USB.begin() when ARDUINO_USB_CDC_ON_BOOT=1.
USBHIDConsumerControl gConsumerControl;
USBHIDKeyboard gKeyboard;
}  // namespace
#endif

namespace carddeck {

void UsbHidTransport::begin() {
#if CONFIG_TINYUSB_HID_ENABLED
    gConsumerControl.begin();
    gKeyboard.begin();
    USB.begin();
#endif
}

bool UsbHidTransport::isMounted() const {
#if CONFIG_TINYUSB_HID_ENABLED
    return static_cast<bool>(USB);
#else
    return false;
#endif
}

bool UsbHidTransport::isCdcConnected() const {
#if ARDUINO_USB_CDC_ON_BOOT && !ARDUINO_USB_MODE
    return static_cast<bool>(Serial);
#else
    return false;
#endif
}

bool UsbHidTransport::sendMediaCommand(MediaCommand cmd) {
#if CONFIG_TINYUSB_HID_ENABLED
    if (!isMounted()) {
        return false;
    }

    uint16_t usage = 0;
    switch (cmd) {
        case MediaCommand::VolumeUp:   usage = CONSUMER_CONTROL_VOLUME_INCREMENT; break;
        case MediaCommand::VolumeDown: usage = CONSUMER_CONTROL_VOLUME_DECREMENT; break;
        case MediaCommand::Mute:       usage = CONSUMER_CONTROL_MUTE; break;
        case MediaCommand::PlayPause:  usage = CONSUMER_CONTROL_PLAY_PAUSE; break;
        case MediaCommand::NextTrack:  usage = CONSUMER_CONTROL_SCAN_NEXT; break;
        case MediaCommand::PrevTrack:  usage = CONSUMER_CONTROL_SCAN_PREVIOUS; break;
        case MediaCommand::Stop:       usage = CONSUMER_CONTROL_STOP; break;
        default:                       return false;
    }

    if (gConsumerControl.press(usage) == 0) {
        return false;
    }
    delay(kHidTapHoldMs);
    gConsumerControl.release();
    return true;
#else
    (void)cmd;
    return false;
#endif
}

bool UsbHidTransport::sendKeyCombo(uint8_t modifiers, uint8_t key) {
#if CONFIG_TINYUSB_HID_ENABLED
    if (!isMounted()) {
        return false;
    }
    KeyReport report = {};
    report.modifiers = modifiers;
    report.keys[0] = key;
    gKeyboard.sendReport(&report);
    delay(kHidTapHoldMs);
    gKeyboard.releaseAll();
    return true;
#else
    (void)modifiers;
    (void)key;
    return false;
#endif
}

}  // namespace carddeck
