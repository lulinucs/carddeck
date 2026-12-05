# CardDeck — Progresso e Decisões Técnicas

## Estado Atual

- **Fase 1 — CardDeck Core:** concluída e validada fisicamente.
- **Fase 2 — Wireless (BLE HID):** concluída e validada fisicamente.
- **Fase 3 — Audio Mixer & Companion (`v0.3.0`):** concluída e **validada fisicamente** pelo usuário (volume real, Now Playing SMTC e mixer por aplicativo com favoritos).
- **Refatoração Multiplataforma (Windows + Linux / Pop!_OS 24.04):** concluída no serviço companion mantendo firmware único agnóstico de SO e protocolo v1 idêntico, sem regressão no Windows.
- **Próxima fase:** **Fase 4 — Macros e System Monitor** (implementando sobre os contratos de `backends/base.py`).
- **Hardware confirmado em runtime:** `M5Cardputer` original (`ESP32-S3 QFN56 rev v0.2`, 8 MB Flash GigaDevice QIO, MAC `c0:4e:30:11:83:18`).
- **Backup de fábrica:** `backups/cardputer_factory_8mb.bin` (8.388.608 bytes, não versionado), verificado via SHA-256 e `esptool.py verify_flash`. Guia em `docs/BACKUP_RESTORE.md`.

## Decisões Técnicas Registradas

1. **Firmware único e agnóstico de SO (`firmware/`):**
   - `espressif32 @ 7.1.3` (`framework-arduinoespressif32 2.0.17`, `m5stack-stamps3`, `upload_speed = 115200`), `M5Cardputer @ 1.1.1`, `M5Unified @ 0.3.1`, `M5GFX @ 0.3.1`, `IRremote @ 5.0.0`, `ArduinoJson @ 7.3.1`.
   - O firmware não contém nenhuma lógica específica de Windows ou Linux — opera exclusivamente sobre USB/BLE HID padrão e NDJSON v1 (`docs/PROTOCOL.md`).
2. **Arquitetura Companion Multiplataforma (`docs/ARCHITECTURE.md`):**
   - Camada comum (`protocol.py`, `serial_link.py`, `service.py`, `backends/base.py`, `backends/__init__.py`) com detecção automática de plataforma (`sys.platform`).
   - `serial_link.py` suporta autodetecção da interface TinyUSB CDC em Windows (`MI_01`) e Linux (`:1.1` / `/dev/ttyACM*`).
   - `backends/windows/`: ativo (`pycaw` + WinRT SMTC); receberá macros e telemetria na Fase 4.
   - `backends/linux/`: scaffold pronto com detecção de sessão Wayland/X11 e retorno honesto de indisponibilidade, aguardando a etapa dedicada do backend Linux (PipeWire/PulseAudio, MPRIS D-Bus, `psutil`/`lm-sensors`/GPU e macros compatíveis com Wayland/X11 no Pop!_OS 24.04).
   - `companion/requirements.txt` usa marcadores PEP 508 (`; sys_platform == "win32"`) para instalação limpa em ambos os SOs.
3. **Protocolo Companion v1 (`docs/PROTOCOL.md`):**
   - NDJSON v1 sobre USB CDC (`DTR=True, RTS=False` em `115200` bps), limite 2048 B, timeout 6 s no firmware, validação de esquema e nenhuma execução arbitrária de comandos.

## Testes Realizados

- [x] Backup 8 MB + `esptool verify_flash` (`verify OK`).
- [x] Fase 1 (CardDeck Core), Fase 2 (BLE HID) e Fase 3 (Audio Mixer + Now Playing) validadas fisicamente no Cardputer + Windows.
- [x] Testes unitários do protocolo v1 e arquitetura multiplataforma (`tests/test_protocol.py` + `tests/test_backends.py` — 8/8 OK).
- [x] Compilação limpa `v0.3.0` (RAM: 20,0% — 65.404 B; Flash: 36,4% — 1.216.249 B).
- [x] Companion refatorado reiniciado e validado ao vivo em `COM5` (`board=M5Cardputer fw=0.3.0`).

## Roadmap Atualizado

1. **Fase 4 — Macros e System Monitor (Windows):** macros autorizadas em `config/macros.json` com múltiplas páginas + telemetria real (`psutil`, GPU/sensores disponíveis) integrados aos contratos `MacroBackend` e `TelemetryBackend`.
2. **Fase 4B — Backend Linux (Pop!_OS 24.04):** implementação completa de `backends/linux/` (PipeWire/PulseAudio, MPRIS D-Bus, `psutil` + `lm-sensors` + GPU, macros compatíveis com Wayland/COSMIC e X11).
3. **Fase 5 — Hermes:** painel de agentes, cotas e notificações.
