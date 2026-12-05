# CardDeck — Progresso e Decisões Técnicas

## Estado Atual

- **Fase 1 — CardDeck Core:** concluída e validada fisicamente no hardware.
- **Fase 2 — Wireless (`v0.2.0`):** implementada, compilada (0 avisos), gravada no Cardputer e enumerada no Windows — **aguardando validação física do BLE HID (pareamento, controles sem fio, reconexão, remoção de bonds e alternância USB/BLE)**.
- **Hardware identificado:** M5Stack Cardputer (`ESP32-S3 QFN56 rev v0.2`, 8 MB Flash GigaDevice QIO, MAC `c0:4e:30:11:83:18`).
- **Backup de fábrica:** `backups/cardputer_factory_8mb.bin` (8.388.608 bytes, não versionado), verificado via SHA-256 e `esptool.py verify_flash`. Guia em `docs/BACKUP_RESTORE.md`.

## Decisões Técnicas Registradas

1. **Stack e versões fixadas (`firmware/platformio.ini`):**
   - `platform = espressif32 @ 7.1.3` (`framework-arduinoespressif32 2.0.17`, `board = m5stack-stamps3`, `default_8MB.csv`, `qio`).
   - `m5stack/M5Cardputer @ 1.1.1`, `m5stack/M5Unified @ 0.3.1`, `m5stack/M5GFX @ 0.3.1`, `z3t0/IRremote @ 5.0.0`.
   - Bibliotecas nativas do core Arduino ESP32 utilizadas sem dependências externas adicionais: `USB`, `BLE` (`BLEHIDDevice`) e `Preferences` (NVS).
2. **Coexistência USB HID + USB CDC (`ARDUINO_USB_MODE=0`, `ARDUINO_USB_CDC_ON_BOOT=1`):**
   - `src/comms/usb_hid.cpp` isolado de `<M5Cardputer.h>` para evitar colisão de macros de teclas.
   - Windows enumera `HID Consumer Control`, `HID Keyboard` e `USB Serial Device (COM5)`.
   - `upload_speed = 115200` mantém a velocidade nativa USB-JTAG (~1,19 Mbps) evitando erros de `SetCommState` em hubs USB.
3. **Bluetooth LE HID (`src/comms/ble_hid.cpp`):**
   - Report Map HOGP composto: Keyboard 6KRO (Report ID 1) + Consumer Control 16-bit (Report ID 2) + Battery Service (`0x180F`).
   - Segurança `ESP_LE_AUTH_BOND` + `ESP_IO_CAP_NONE` com troca de IRK/LTK para reconexão automática no Windows 10/11 e reativação de CCCD (`BLE2902`) em `onConnect`.
   - Inicialização sob demanda (`ensureInitialized()`) e controle explícito `setEnabled(bool)` — sem `BLEDevice::deinit(true)` para permitir alternância livre entre `USB` e `BLE` sem reiniciar o dispositivo.
   - Remoção de pareamentos via `esp_ble_remove_bond_device` protegida por confirmação dupla (`Fn + X` 2× em 4 s).
4. **Seleção explícita de transporte e NVS (`src/core/storage.cpp`):**
   - Comandos HID são enviados **exclusivamente** pelo transporte selecionado (`USB` ou `BLE`), evitando duplicação mesmo quando conectado ao cabo carregando.
   - Transporte ativo e brilho são persistidos na NVS (`carddeck`), com debounce de 1,5 s ao ajustar brilho.
5. **Teclado 4×14 e UI retrô (`src/hardware/keyboard.cpp`, `src/ui/`):**
   - Debounce por tecla (25 ms), repetição controlada em volume/brilho, despertar da tela sem disparar ações.
   - `M5GFX 0.3.1` usa `rotation_offset = 1` no Cardputer, portanto `setRotation(0)` fornece paisagem 240 × 135.

## Testes Realizados

- [x] Backup completo de 8 MB + validação `esptool verify_flash` (`verify OK`).
- [x] Fase 1 validada fisicamente (rotação paisagem, tela, navegação e controles USB HID no Windows).
- [x] Fase 2 compilada sem avisos (RAM: 19,1% — 62.684 B; Flash: 35,9% — 1.201.077 B).
- [x] Fase 2 gravada na `COM3` (1190 kbit/s, hash verificado) e reenumerada automaticamente na `COM5` + HID composto.
- [ ] Validação física da Fase 2 com o usuário: alternância `Fn + T`, pareamento `CardDeck` no Windows, controles multimídia sem fio (cabo desconectado), reconexão automática, persistência após reinício e `Fn + X` (remover pareamento).

## Problemas Encontrados e Soluções

- **Dependência `M5GFX @ 0.2.15` ausente:** migrado para `M5Unified @ 0.3.1` e `M5GFX @ 0.3.1`.
- **Orientação 90° deslocada:** corrigido para `setRotation(0)` com fallback para paisagem em `board.cpp`.
- **Erro `PermissionError / Cannot configure port` em upload via hub USB em 460800/921600:** resolvido mantendo `upload_speed = 115200` (sem troca de baud no USB-JTAG nativo).

## Próximos Passos

1. Validar fisicamente a **Fase 2 (BLE HID)** com o usuário.
2. Somente após validação da Fase 2: iniciar **Fase 3 — Audio Mixer** (serviço companion Python com `pycaw` + `pyserial`, protocolo serial versionado sobre USB CDC, volume real, mixer por aplicativo e metadados de reprodução).
