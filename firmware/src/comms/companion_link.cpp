#include "comms/companion_link.h"

#include <Arduino.h>
#include <ArduinoJson.h>
#include <cstdio>
#include <cstring>

#include "core/config.h"

namespace carddeck {

namespace {

constexpr int kProtocolVersion = 1;
constexpr uint8_t kMixerVisibleRows = 4;

void copyStr(char* dst, size_t dstSize, const char* src) {
    if (!dst || dstSize == 0) {
        return;
    }
    if (!src) {
        dst[0] = '\0';
        return;
    }
    std::snprintf(dst, dstSize, "%s", src);
}

void writeJsonLine(const JsonDocument& doc) {
    serializeJson(doc, Serial);
    Serial.write('\n');
}

}  // namespace

void CompanionLink::begin(const char* boardName) {
    boardName_ = boardName ? boardName : "M5Cardputer";
    rxLen_ = 0;
    rxOverflow_ = false;
    sendHello();
}

void CompanionLink::sendHello() {
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "hello";
    doc["fw"] = CARDDECK_VERSION;
    doc["board"] = boardName_;
    writeJsonLine(doc);
}

void CompanionLink::sendPong() {
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "pong";
    writeJsonLine(doc);
}

void CompanionLink::sendMasterVolumeDelta(int8_t delta) {
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "master_vol";
    doc["delta"] = delta;
    writeJsonLine(doc);
}

void CompanionLink::sendMasterMuteToggle() {
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "master_mute";
    writeJsonLine(doc);
}

void CompanionLink::sendAppVolumeDelta(const char* appId, int8_t delta) {
    if (!appId || appId[0] == '\0') {
        return;
    }
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "app_vol";
    doc["id"] = appId;
    doc["delta"] = delta;
    writeJsonLine(doc);
}

void CompanionLink::sendAppMuteToggle(const char* appId) {
    if (!appId || appId[0] == '\0') {
        return;
    }
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "app_mute";
    doc["id"] = appId;
    writeJsonLine(doc);
}

void CompanionLink::sendAppPinToggle(const char* appId) {
    if (!appId || appId[0] == '\0') {
        return;
    }
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "app_pin";
    doc["id"] = appId;
    writeJsonLine(doc);
}

void CompanionLink::sendRefresh() {
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "refresh";
    writeJsonLine(doc);
}

bool CompanionLink::update(AppState& state, uint32_t nowMs) {
    bool changed = false;

    while (Serial.available() > 0) {
        const int raw = Serial.read();
        if (raw < 0) {
            break;
        }
        const char ch = static_cast<char>(raw);

        if (ch == '\r') {
            continue;
        }
        if (ch == '\n') {
            if (!rxOverflow_ && rxLen_ > 0) {
                rxBuf_[rxLen_] = '\0';
                if (processLine(rxBuf_, state, nowMs)) {
                    changed = true;
                }
            }
            rxLen_ = 0;
            rxOverflow_ = false;
            continue;
        }

        if (rxOverflow_) {
            continue;
        }

        if (rxLen_ + 1 < kRxBufferSize) {
            rxBuf_[rxLen_++] = ch;
        } else {
            rxOverflow_ = true;
            rxLen_ = 0;
        }
    }

    // Enforce companion heartbeat timeout so stale PC data is never displayed
    if (state.companion.connected && (nowMs - state.companion.lastRxMs) > kTimeoutMs) {
        clearStaleData(state);
        changed = true;
    }

    return changed;
}

void CompanionLink::clearStaleData(AppState& state) {
    state.companion.connected = false;
    state.device.companionConnected = false;

    copyStr(state.companion.now.status, sizeof(state.companion.now.status), "NONE");
    state.companion.now.title[0] = '\0';
    state.companion.now.artist[0] = '\0';
    state.companion.now.app[0] = '\0';

    state.companion.mixer.masterVolume = -1;
    state.companion.mixer.masterMuted = false;
    state.companion.mixer.appCount = 0;
    state.companion.mixer.selectedChannel = 0;
    state.companion.mixer.scrollOffset = 0;
    state.companion.mixer.selectedAppId[0] = '\0';
}

void CompanionLink::clampMixerSelection(MixerState& mixer) {
    // If an app was selected, keep following that same app even if list order changed
    if (mixer.selectedChannel > 0 && mixer.selectedAppId[0] != '\0') {
        bool found = false;
        for (uint8_t i = 0; i < mixer.appCount; ++i) {
            if (std::strcmp(mixer.apps[i].id, mixer.selectedAppId) == 0) {
                mixer.selectedChannel = static_cast<uint8_t>(i + 1);
                found = true;
                break;
            }
        }
        if (!found) {
            mixer.selectedAppId[0] = '\0';
        }
    }

    const uint8_t totalChannels = static_cast<uint8_t>(1 + mixer.appCount);
    if (mixer.selectedChannel >= totalChannels) {
        mixer.selectedChannel = (totalChannels > 0) ? static_cast<uint8_t>(totalChannels - 1) : 0;
    }

    if (mixer.selectedChannel > 0) {
        copyStr(mixer.selectedAppId,
                sizeof(mixer.selectedAppId),
                mixer.apps[mixer.selectedChannel - 1].id);
    } else {
        mixer.selectedAppId[0] = '\0';
    }

    if (mixer.selectedChannel < mixer.scrollOffset) {
        mixer.scrollOffset = mixer.selectedChannel;
    } else if (mixer.selectedChannel >= mixer.scrollOffset + kMixerVisibleRows) {
        mixer.scrollOffset = static_cast<uint8_t>(mixer.selectedChannel - kMixerVisibleRows + 1);
    }

    if (totalChannels <= kMixerVisibleRows) {
        mixer.scrollOffset = 0;
    } else if (mixer.scrollOffset > totalChannels - kMixerVisibleRows) {
        mixer.scrollOffset = static_cast<uint8_t>(totalChannels - kMixerVisibleRows);
    }
}

bool CompanionLink::processLine(const char* line, AppState& state, uint32_t nowMs) {
    JsonDocument doc;
    if (deserializeJson(doc, line) != DeserializationError::Ok) {
        return false;
    }

    if (doc["v"].as<int>() != kProtocolVersion) {
        return false;
    }

    const char* type = doc["t"] | "";
    if (type[0] == '\0') {
        return false;
    }

    const bool wasConnected = state.companion.connected;
    state.companion.connected = true;
    state.companion.lastRxMs = nowMs;
    state.device.companionConnected = true;

    if (std::strcmp(type, "hello") == 0) {
        sendHello();
        return !wasConnected;
    }

    if (std::strcmp(type, "ping") == 0) {
        sendPong();
        return !wasConnected;
    }

    if (std::strcmp(type, "state") == 0) {
        MixerState& mixer = state.companion.mixer;

        JsonObjectConst master = doc["m"].as<JsonObjectConst>();
        if (!master.isNull()) {
            int vol = master["vol"] | -1;
            if (vol < -1) vol = -1;
            if (vol > 100) vol = 100;
            mixer.masterVolume = static_cast<int8_t>(vol);
            mixer.masterMuted = master["mute"] | false;
        }

        JsonObjectConst nowObj = doc["now"].as<JsonObjectConst>();
        if (!nowObj.isNull()) {
            copyStr(state.companion.now.status, sizeof(state.companion.now.status), nowObj["st"] | "NONE");
            copyStr(state.companion.now.title, sizeof(state.companion.now.title), nowObj["title"] | "");
            copyStr(state.companion.now.artist, sizeof(state.companion.now.artist), nowObj["artist"] | "");
            copyStr(state.companion.now.app, sizeof(state.companion.now.app), nowObj["app"] | "");
        }

        JsonArrayConst apps = doc["apps"].as<JsonArrayConst>();
        uint8_t count = 0;
        if (!apps.isNull()) {
            for (JsonObjectConst item : apps) {
                if (count >= kMaxMixerApps) {
                    break;
                }
                MixerAppEntry& entry = mixer.apps[count];
                copyStr(entry.id, sizeof(entry.id), item["id"] | "");
                copyStr(entry.name, sizeof(entry.name), item["name"] | "App");
                int v = item["vol"] | 0;
                if (v < 0) v = 0;
                if (v > 100) v = 100;
                entry.volume = static_cast<int8_t>(v);
                entry.muted = item["mute"] | false;
                entry.pinned = item["pin"] | false;
                if (entry.id[0] != '\0') {
                    count++;
                }
            }
        }
        mixer.appCount = count;
        clampMixerSelection(mixer);
        return true;
    }

    return !wasConnected;
}

}  // namespace carddeck
