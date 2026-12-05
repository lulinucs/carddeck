# CardDeck — Progresso e Decisões Técnicas

## Estado Atual

- **Fase ativa:** Fase 1 — CardDeck Core (**validada fisicamente pelo usuário**). Iniciando **Fase 2 — Wireless (BLE HID)**.
- **Hardware identificado:** M5Stack Cardputer (`ESP32-S3 QFN56 rev v0.2`, 8 MB Flash GigaDevice QIO, MAC `c0:4e:30:11:83:18`).
  - Detecção de revisão `M5Cardputer` vs `M5Cardputer-ADV` feita em runtime pelo `M5Unified` (`M5.getBoard()`) e exibida ao vivo na tela `4: SYSTEM`.
- **Backup de fábrica:** `backups/cardputer_factory_8mb.bin` (8.388.608 bytes, não versionado), verificado via SHA-256 e `esptool.py verify_flash`. Guia em `docs/BACKUP_RESTORE.md`.

## Decisões Técnicas Registradas

1. **Stack e versões fixadas (`firmware/platformio.ini`):**
   - `platform = espressif32 @ 7.1.3` (`framework-arduinoespressif32 2.0.17`, `board = m5stack-stamps3`, `default_8MB.csv`, `qio`).
   - `m5stack/M5Cardputer @ 1.1.1`, `m5stack/M5Unified @ 0.3.1`, `m5stack/M5GFX @ 0.3.1`, `z3t0/IRremote @ 5.0.0`.
   - Inicialmente `M5GFX @ 0.2.15` não existia no registry do PlatformIO; ajustado para a versão compatível `0.3.1` junto de `M5Unified @ 0.3.1`.
2. **Coexistência USB HID + USB CDC (`ARDUINO_USB_MODE=0`, `ARDUINO_USB_CDC_ON_BOOT=1`):**
   - Instâncias globais `USBHIDConsumerControl` e `USBHIDKeyboard` em `src/comms/usb_hid.cpp` registram os descritores HID antes de `app_main()` invocar `USB.begin()`.
   - `usb_hid.cpp` é estritamente isolado de `<M5Cardputer.h>` para evitar colisão de macros (`KEY_BACKSPACE`, `KEY_TAB`, etc. têm valores diferentes entre `M5Cardputer` e `USBHIDKeyboard`).
   - Windows enumerou corretamente como dispositivo composto (`VID_303A&PID_1001`): `HID-compliant consumer control device`, `HID Keyboard Device` e `USB Serial Device (COM5)`.
3. **Teclado 4×14 determinístico (`src/hardware/keyboard.cpp` + `keymap.h`):**
   - Varredura direta das coordenadas `(x, y)` de `M5Cardputer.Keyboard.keyList()` com debounce por tecla (`25 ms`), detecção de borda (`Pressed`/`Released`), ação travada no momento do pressionamento e repetição controlada (`320 ms` / `85 ms`) apenas para ações repetíveis (`Q`/`W` volume, brilho e navegação vertical).
   - Primeira tecla pressionada com a tela esmaecida (`90 s`) ou suspensa (`5 min`) apenas desperta o display sem disparar comandos HID.
4. **UI retrô sem flicker (`src/ui/renderer.cpp` + `screens.cpp`):**
   - Sprite completo `M5Canvas` 240 × 135 (16-bit, ~63 KB) renderizado sob demanda (`dirty` + decay leve do medidor + polling 1 Hz).
   - Telas de fases futuras (`MIXER`, `MACROS`, `SYSTEM` PC e `HERMES`) exibem explicitamente o status de indisponibilidade, sem nenhum dado fictício.

## Testes Realizados

- [x] Backup completo de 8 MB + validação `esptool verify_flash` (`verify OK`).
- [x] Compilação limpa (`pio run`, 0 erros, 0 avisos — RAM: 11,3%, Flash: 17,1%).
- [x] Gravação via `COM3` com verificação de hash concluída.
- [x] Enumeração USB no Windows confirmada: Composite Device + HID Consumer Control + HID Keyboard + USB CDC (`COM5`), todos com status `OK`.
- [x] Validação física com o usuário: tela corrigida para paisagem 240×135 (`setRotation(0)` no `M5GFX 0.3.1`, que já aplica `rotation_offset = 1`) e controles do modo `1: MEDIA` validados no Windows.

## Problemas Encontrados e Soluções

- **Dependência inexistente (`M5GFX @ 0.2.15`) e ambiguidade de `IRremote`:** resolvido fixando `M5Unified @ 0.3.1`, `M5GFX @ 0.3.1` e `z3t0/IRremote @ 5.0.0`.
- **Padrão C++11 no GCC 8.4 (`arduino-esp32 2.0.17`):** ajustados construtores de `InputEvent` e namespaces aninhados (`namespace carddeck { namespace ui { ... } }`).
- **Orientação da tela 90° deslocada:** `M5GFX 0.3.1` já configura `rotation_offset = 1` em `esp32s3_board_data.hpp` para `M5Cardputer`; ajustado `board.cpp` para `setRotation(0)` com fallback para `1` se retrato.
- **Queda USB em `921600` baud via hub:** reduzido `upload_speed` para `460800` e habilitado `use_1200bps_touch` + `wait_for_upload_port` em `platformio.ini`.

## Próximos Passos

1. Aguardar validação física da Fase 1 com o usuário (e ajustar qualquer detalhe de ergonomia, contraste ou mapeamento se necessário).
2. Validar regravação incremental pela porta CDC (`COM5` -> auto-bootloader) após eventuais ajustes.
3. Somente após aprovação da Fase 1: iniciar **Fase 2 — Wireless** (Bluetooth LE HID, seleção explícita de transporte USB/BLE, pareamento e persistência em NVS).
