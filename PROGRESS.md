# CardDeck — Progresso e Decisões Técnicas

## Estado Atual

- **Fase 1 — CardDeck Core:** concluída e validada fisicamente.
- **Fase 2 — Wireless (BLE HID):** concluída e validada fisicamente.
- **Fase 3 — Audio Mixer & Companion (`v0.3.0`):** implementada, compilada (0 avisos), gravada no Cardputer com auto-reflash via `COM5` e conectada em tempo real ao serviço Python companion (`CardDeck handshake: board=M5Cardputer fw=0.3.0`) — **aguardando validação física do mixer e metadados de reprodução pelo usuário**.
- **Hardware confirmado em runtime:** `M5Cardputer` original (`ESP32-S3 QFN56 rev v0.2`, 8 MB Flash GigaDevice QIO, MAC `c0:4e:30:11:83:18`).
- **Backup de fábrica:** `backups/cardputer_factory_8mb.bin` (8.388.608 bytes, não versionado), verificado via SHA-256 e `esptool.py verify_flash`. Guia em `docs/BACKUP_RESTORE.md`.

## Decisões Técnicas Registradas

1. **Stack e versões fixadas (`firmware/platformio.ini`):**
   - `platform = espressif32 @ 7.1.3` (`framework-arduinoespressif32 2.0.17`, `board = m5stack-stamps3`, `default_8MB.csv`, `qio`, `upload_speed = 115200`).
   - `m5stack/M5Cardputer @ 1.1.1`, `m5stack/M5Unified @ 0.3.1`, `m5stack/M5GFX @ 0.3.1`, `z3t0/IRremote @ 5.0.0`, `bblanchon/ArduinoJson @ 7.3.1`.
   - Bibliotecas nativas do core: `USB`, `BLE` (`BLEHIDDevice`) e `Preferences` (NVS).
2. **Protocolo Companion v1 (`docs/PROTOCOL.md`, `firmware/src/comms/companion_link.cpp`, `companion/`):**
   - NDJSON versionado (`v=1`, limite 2048 B) sobre USB CDC (`COM5`, interface `MI_01`), coexistindo com USB HID.
   - `DTR=True, RTS=False` em `115200` bps ativa `tud_cdc_n_connected()` no TinyUSB sem acionar reset de bootloader.
   - Timeout de `6 s` no firmware limpa imediatamente dados em cache caso o companion seja fechado ou o cabo desconectado.
3. **Serviço Companion Python (`companion/carddeck_companion/`):**
   - Ambiente isolado em `companion/.venv` (Python 3.12): `pycaw` (volume geral + sessões de áudio agrupadas por processo), `pyserial` (autodetecção de `MI_01` + reconexão) e `winrt-Windows.Media.Control` (metadados SMTC ao vivo).
   - Favoritos fixados persistidos em `config/mixer_favorites.json`.
   - Validação de esquema em todas as mensagens; nenhuma execução arbitrária de comandos permitida.
4. **Wireless BLE HID & Persistência (`v0.2.0`):**
   - Seleção explícita `USB` ↔ `BLE` (`Fn + T`/`Fn + B`) sem duplicação de comandos; bonding seguro e `Fn + X` (2×) para limpar bonds; brilho e transporte salvos em NVS.

## Testes Realizados

- [x] Backup 8 MB + `esptool verify_flash` (`verify OK`).
- [x] Fase 1 (CardDeck Core) e Fase 2 (BLE HID) validadas fisicamente.
- [x] Testes unitários do protocolo v1 (`tests/test_protocol.py` — 4/4 OK).
- [x] Compilação limpa Fase 3 (RAM: 20,0% — 65.404 B; Flash: 36,4% — 1.216.249 B).
- [x] Gravação automática via `COM5` (`1200bps` → `COM3`, 1126,8 kbit/s, hash verificado).
- [x] Handshake bidirecional ao vivo verificado no daemon companion (`board=M5Cardputer fw=0.3.0` em `COM5`).
- [ ] Validação física da Fase 3 com o usuário: `PC:OK` na barra superior, volume real + faixa/artista em `1: MEDIA`, seleção e controle individual de apps + mute + fixar favorito (`*`) em `2: MIXER`.

## Problemas Encontrados e Soluções

- **TinyUSB CDC TX silencioso sem DTR:** `USBCDC::write()` exige `tud_cdc_n_connected()` (`DTR=True`); ajustado `serial_link.py` para `dtr=True, rts=False`, habilitando fluxo bidirecional sem acionar bootloader.
- **Loop de `hello` entre companion e firmware:** removido o reenvio de `hello` ao receber `hello` no companion (responde diretamente com `state`), resultando em handshake único limpo.
- **Ruído de logs do `comtypes` em `--verbose`:** silenciado `logging.getLogger("comtypes")` para `WARNING`.

## Próximos Passos

1. Validar fisicamente a **Fase 3 (Audio Mixer + Now Playing)** com o usuário (serviço companion já rodando em segundo plano).
2. Somente após validação da Fase 3: iniciar **Fase 4 — Macros e System Monitor** (macros autorizadas via `config/macros.json` com múltiplas páginas + telemetria real do PC via `psutil` / sensores disponíveis na tela `4: SYSTEM`).
