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

}  // namespace

void CompanionLink::writeRawLine(const uint8_t* data, size_t len) {
    if (!data || len == 0) {
        return;
    }
    if (activeChannel_ == CompanionChannel::BleGatt && ble_ && ble_->isConnected()) {
        ble_->sendCompanionLine(data, len);
        return;
    }
    if (activeChannel_ == CompanionChannel::UsbCdc) {
        Serial.write(data, len);
        return;
    }
    // Fallback when no channel has been latched yet
    if (Serial) {
        Serial.write(data, len);
    } else if (ble_ && ble_->isConnected()) {
        ble_->sendCompanionLine(data, len);
    }
}

namespace {
size_t serializeLine(const JsonDocument& doc, char* outBuf, size_t outCap) {
    const size_t len = serializeJson(doc, outBuf, outCap - 2);
    if (len == 0 || len >= outCap - 1) {
        return 0;
    }
    outBuf[len] = '\n';
    return len + 1;
}
}  // namespace

void CompanionLink::begin(const char* boardName, BleHidTransport* bleTransport) {
    boardName_ = boardName ? boardName : "M5Cardputer";
    ble_ = bleTransport;
    activeChannel_ = CompanionChannel::None;
    Serial.setRxBufferSize(4096);
    Serial.setTxTimeoutMs(50);
    usbRx_.len = 0;
    usbRx_.overflow = false;
    bleRx_.len = 0;
    bleRx_.overflow = false;
    sendHello();
}

void CompanionLink::sendHello(const char* currentMode) {
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "hello";
    doc["fw"] = CARDDECK_VERSION;
    doc["board"] = boardName_;
    doc["mode"] = currentMode ? currentMode : "MEDIA";
    char outBuf[256];
    const size_t n = serializeLine(doc, outBuf, sizeof(outBuf));
    writeRawLine(reinterpret_cast<const uint8_t*>(outBuf), n);
}

void CompanionLink::sendPong() {
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "pong";
    char outBuf[64];
    const size_t n = serializeLine(doc, outBuf, sizeof(outBuf));
    writeRawLine(reinterpret_cast<const uint8_t*>(outBuf), n);
}

void CompanionLink::sendMode(const char* modeName) {
    if (!modeName || modeName[0] == '\0') {
        return;
    }
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "mode";
    doc["mode"] = modeName;
    char outBuf[96];
    const size_t n = serializeLine(doc, outBuf, sizeof(outBuf));
    writeRawLine(reinterpret_cast<const uint8_t*>(outBuf), n);
}

void CompanionLink::sendDisplayCommand(const char* cmd) {
    if (!cmd || cmd[0] == '\0') {
        return;
    }
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "disp_cmd";
    doc["cmd"] = cmd;
    char outBuf[96];
    const size_t n = serializeLine(doc, outBuf, sizeof(outBuf));
    writeRawLine(reinterpret_cast<const uint8_t*>(outBuf), n);
}

void CompanionLink::sendMasterVolumeDelta(int8_t delta) {
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "master_vol";
    doc["delta"] = delta;
    char outBuf[96];
    const size_t n = serializeLine(doc, outBuf, sizeof(outBuf));
    writeRawLine(reinterpret_cast<const uint8_t*>(outBuf), n);
}

void CompanionLink::sendMasterMuteToggle() {
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "master_mute";
    char outBuf[64];
    const size_t n = serializeLine(doc, outBuf, sizeof(outBuf));
    writeRawLine(reinterpret_cast<const uint8_t*>(outBuf), n);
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
    char outBuf[160];
    const size_t n = serializeLine(doc, outBuf, sizeof(outBuf));
    writeRawLine(reinterpret_cast<const uint8_t*>(outBuf), n);
}

void CompanionLink::sendAppMuteToggle(const char* appId) {
    if (!appId || appId[0] == '\0') {
        return;
    }
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "app_mute";
    doc["id"] = appId;
    char outBuf[128];
    const size_t n = serializeLine(doc, outBuf, sizeof(outBuf));
    writeRawLine(reinterpret_cast<const uint8_t*>(outBuf), n);
}

void CompanionLink::sendAppPinToggle(const char* appId) {
    if (!appId || appId[0] == '\0') {
        return;
    }
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "app_pin";
    doc["id"] = appId;
    char outBuf[128];
    const size_t n = serializeLine(doc, outBuf, sizeof(outBuf));
    writeRawLine(reinterpret_cast<const uint8_t*>(outBuf), n);
}

void CompanionLink::sendMacroRun(const char* macroId) {
    if (!macroId || macroId[0] == '\0') {
        return;
    }
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "macro_run";
    doc["id"] = macroId;
    char outBuf[128];
    const size_t n = serializeLine(doc, outBuf, sizeof(outBuf));
    writeRawLine(reinterpret_cast<const uint8_t*>(outBuf), n);
}

void CompanionLink::sendRefresh() {
    JsonDocument doc;
    doc["v"] = kProtocolVersion;
    doc["t"] = "refresh";
    char outBuf[64];
    const size_t n = serializeLine(doc, outBuf, sizeof(outBuf));
    writeRawLine(reinterpret_cast<const uint8_t*>(outBuf), n);
}

bool CompanionLink::feedByte(LineBuffer& lb,
                             char ch,
                             CompanionChannel srcChannel,
                             AppState& state,
                             uint32_t nowMs) {
    if (ch == '\r') {
        return false;
    }
    if (ch == '\n') {
        bool changed = false;
        if (!lb.overflow && lb.len > 0) {
            lb.buf[lb.len] = '\0';
            changed = processLine(lb.buf, srcChannel, state, nowMs);
        }
        lb.len = 0;
        lb.overflow = false;
        return changed;
    }
    if (lb.overflow) {
        return false;
    }
    if (lb.len + 1 < kRxBufferSize) {
        lb.buf[lb.len++] = ch;
    } else {
        lb.overflow = true;
        lb.len = 0;
    }
    return false;
}

bool CompanionLink::update(AppState& state, uint32_t nowMs) {
    bool changed = false;

    // 1. Drain USB CDC Serial
    while (Serial.available() > 0) {
        const int raw = Serial.read();
        if (raw < 0) {
            break;
        }
        if (feedByte(usbRx_, static_cast<char>(raw), CompanionChannel::UsbCdc, state, nowMs)) {
            changed = true;
        }
    }

    // 2. Drain BLE GATT Companion Service
    if (ble_ && ble_->isConnected()) {
        uint8_t chunk[128];
        size_t got = 0;
        while ((got = ble_->readCompanionBytes(chunk, sizeof(chunk))) > 0) {
            for (size_t i = 0; i < got; ++i) {
                if (feedByte(bleRx_, static_cast<char>(chunk[i]), CompanionChannel::BleGatt, state, nowMs)) {
                    changed = true;
                }
            }
        }
    }

    // 3. Enforce companion heartbeat timeout so stale PC data is never displayed
    if (state.companion.connected && (nowMs - state.companion.lastRxMs) > kTimeoutMs) {
        clearStaleData(state);
        changed = true;
    }

    return changed;
}

void CompanionLink::clearStaleData(AppState& state) {
    activeChannel_ = CompanionChannel::None;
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

    state.companion.macros.pageCount = 0;
    state.companion.macros.currentPage = 0;
    state.companion.macros.flashSlot = -1;
    state.companion.macros.lastAckMsg[0] = '\0';

    state.companion.sys.valid = false;
    state.companion.sys.topCount = 0;
}

void CompanionLink::clampMixerSelection(MixerState& mixer) {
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

bool CompanionLink::processLine(const char* line,
                                CompanionChannel srcChannel,
                                AppState& state,
                                uint32_t nowMs) {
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
    activeChannel_ = srcChannel;
    state.companion.connected = true;
    state.companion.lastRxMs = nowMs;
    state.device.companionConnected = true;

    if (std::strcmp(type, "hello") == 0) {
        sendHello(appModeName(state.mode));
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

    if (std::strcmp(type, "macros") == 0) {
        MacrosDeckState& deck = state.companion.macros;
        JsonArrayConst pages = doc["pages"].as<JsonArrayConst>();
        uint8_t pCount = 0;
        if (!pages.isNull()) {
            for (JsonObjectConst pObj : pages) {
                if (pCount >= kMaxMacroPages) {
                    break;
                }
                MacroPage& page = deck.pages[pCount];
                copyStr(page.name, sizeof(page.name), pObj["name"] | "PAGE");
                uint8_t iCount = 0;
                JsonArrayConst items = pObj["items"].as<JsonArrayConst>();
                if (!items.isNull()) {
                    for (JsonObjectConst item : items) {
                        if (iCount >= kMaxMacrosPerPage) {
                            break;
                        }
                        MacroItem& dst = page.items[iCount];
                        copyStr(dst.id, sizeof(dst.id), item["id"] | "");
                        copyStr(dst.label, sizeof(dst.label), item["lbl"] | dst.id);
                        if (dst.id[0] != '\0') {
                            iCount++;
                        }
                    }
                }
                page.itemCount = iCount;
                pCount++;
            }
        }
        deck.pageCount = pCount;
        if (deck.pageCount == 0) {
            deck.currentPage = 0;
        } else if (deck.currentPage >= deck.pageCount) {
            deck.currentPage = static_cast<uint8_t>(deck.pageCount - 1);
        }
        return true;
    }

    if (std::strcmp(type, "macro_ack") == 0) {
        MacrosDeckState& deck = state.companion.macros;
        deck.lastAckOk = doc["ok"] | false;
        copyStr(deck.lastAckMsg, sizeof(deck.lastAckMsg), doc["msg"] | (deck.lastAckOk ? "OK" : "ERR"));
        deck.lastAckMs = nowMs;
        return true;
    }

    if (std::strcmp(type, "hid_key") == 0) {
        state.companion.pendingHidKey.modifiers = static_cast<uint8_t>(doc["mod"] | 0);
        state.companion.pendingHidKey.key = static_cast<uint8_t>(doc["key"] | 0);
        state.companion.pendingHidKey.pending = (state.companion.pendingHidKey.key != 0);
        return false;
    }

    if (std::strcmp(type, "disp_ack") == 0) {
        const bool blk = doc["blk"] | false;
        const bool info = doc["info"] | true;
        const char* mode = doc["mode"] | "OVERVIEW";
        if (blk) {
            copyStr(state.companion.pendingDispToast, sizeof(state.companion.pendingDispToast), "TV:BLACKOUT");
            state.companion.pendingDispAmber = true;
        } else if (!info) {
            copyStr(state.companion.pendingDispToast, sizeof(state.companion.pendingDispToast), "TV:MINIMAL");
            state.companion.pendingDispAmber = false;
        } else {
            char tmp[20];
            std::snprintf(tmp, sizeof(tmp), "TV:%.10s", mode);
            copyStr(state.companion.pendingDispToast, sizeof(state.companion.pendingDispToast), tmp);
            state.companion.pendingDispAmber = false;
        }
        return true;
    }

    if (std::strcmp(type, "sys") == 0) {
        SystemTelemetry& sys = state.companion.sys;
        sys.valid = true;
        sys.cpuPct = static_cast<int8_t>(doc["cpu"] | -1);
        sys.gpuPct = static_cast<int8_t>(doc["gpu"] | -1);
        sys.ramPct = static_cast<int8_t>(doc["ram"] | -1);
        sys.ramUsedGb = doc["ram_u"] | 0.0f;
        sys.ramTotalGb = doc["ram_t"] | 0.0f;
        sys.cpuTempC = static_cast<int16_t>(doc["ctemp"] | -1);
        sys.gpuTempC = static_cast<int16_t>(doc["gtemp"] | -1);
        sys.netRxKbps = doc["rx"] | -1;
        sys.netTxKbps = doc["tx"] | -1;
        sys.diskFreeGb = doc["disk_f"] | -1;
        sys.diskPct = static_cast<int8_t>(doc["disk_p"] | -1);
        sys.uptimeSec = doc["up"] | -1;

        JsonArrayConst top = doc["top"].as<JsonArrayConst>();
        uint8_t tCount = 0;
        if (!top.isNull()) {
            for (JsonObjectConst p : top) {
                if (tCount >= kMaxTopProcesses) {
                    break;
                }
                TopProcessEntry& dst = sys.top[tCount];
                copyStr(dst.name, sizeof(dst.name), p["n"] | "");
                int c = p["c"] | 0;
                if (c < 0) c = 0;
                if (c > 100) c = 100;
                dst.cpuPct = static_cast<uint8_t>(c);
                int m = p["m"] | 0;
                if (m < 0) m = 0;
                if (m > 65535) m = 65535;
                dst.memMb = static_cast<uint16_t>(m);
                if (dst.name[0] != '\0') {
                    tCount++;
                }
            }
        }
        sys.topCount = tCount;
        return true;
    }

    return !wasConnected;
}

}  // namespace carddeck
