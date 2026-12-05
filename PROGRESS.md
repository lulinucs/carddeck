# CardDeck — Progresso e Decisões Técnicas

## Estado Atual

- **Fase 1 — CardDeck Core:** concluída e validada fisicamente.
- **Fase 2 — Wireless (BLE HID):** concluída e validada fisicamente.
- **Fase 3 — Audio Mixer & Companion + Arquitetura Multiplataforma:** concluída e validada fisicamente.
- **Fase 4 — Macros e System Monitor + Companion 100% BLE (`v0.4.0`):**
  - Corrigido o envio USB CDC (`setRxBufferSize(4096)`, pacotes atômicos no firmware e pulso `DTR False→True` no companion) que descartava `macro_run` após hot-replug.
  - Adicionado **BLE GATT Companion Service (NUS criptografado)** no mesmo servidor BLE do `CardDeck` + cliente `bleak` multiplataforma ([ble_link.py](companion/carddeck_companion/ble_link.py)), permitindo música, mixer, macros e telemetria **100% sem cabo** (zero Wi-Fi/DNS) com troca automática USB ↔ BLE.
  - Compilação limpa (`RAM: 22,2%`, `Flash: 36,7%`), 9/9 testes OK — **aguardando reconexão USB para gravação e validação física**.
- **Hardware confirmado:** `M5Cardputer` original (`ESP32-S3 QFN56 rev v0.2`, 8 MB Flash GigaDevice QIO, MAC `c0:4e:30:11:83:18`).
- **Backup de fábrica:** `backups/cardputer_factory_8mb.bin` (8.388.608 bytes, não versionado), verificado via SHA-256 e `esptool.py verify_flash`. Guia em `docs/BACKUP_RESTORE.md`.

## Decisões Técnicas Registradas

1. **Firmware único agnóstico de SO (`firmware/`):**
   - `espressif32 @ 7.1.3`, `M5Cardputer @ 1.1.1`, `M5Unified @ 0.3.1`, `M5GFX @ 0.3.1`, `IRremote @ 5.0.0`, `ArduinoJson @ 7.3.1`.
   - Zero lógica específica de SO; mesma imagem opera em Windows e Linux via HID padrão e NDJSON v1.
2. **Macros seguras e personalizáveis (`config/macros.json`, `backends/windows/macros.py`):**
   - Apenas macros cadastradas localmente por `id` são executadas (IDs desconhecidos são rejeitados com `UNKNOWN`).
   - Hot-reload automático ao salvar `config/macros.json` sem recompilar firmware nem reiniciar o companion.
   - Suporte a `mic_mute` (real via `pycaw` `IAudioEndpointVolume`), `screenshot`, `lock_screen`, `switch_window`, `desktop_prev`, `desktop_next`, `hotkey` (Win32 `SendInput` 64-bit), `open_app`, `open_url` e `run_script` (sem `shell=True`).
   - Grade 2×3 ergonômica no Cardputer usando `Q/W/E` (linha superior) e `A/S/D` (linha inferior), com troca de página por `[`/`]`/`;`/`.`/`Espaço`.
3. **Telemetria real sem valores fictícios (`backends/windows/telemetry.py`):**
   - `psutil` (CPU %, RAM % e GB, Disco % e GB livres, tráfego de rede RX/TX em KB/s, uptime, Top 4 processos por CPU/RAM) + `nvidia-smi` (GPU % e temperatura real na GTX 1650).
   - Temperatura de CPU no Windows reporta `-1` → exibida honestamente como `N/A`.
   - Tela `4: SYSTEM` dividida em 2 subpáginas (`1/2`: medidores e rede/temp/uptime; `2/2`: Top 4 processos + diagnósticos do Cardputer).

## Testes Realizados

- [x] Backup 8 MB + `esptool verify_flash` (`verify OK`).
- [x] Fases 1, 2 e 3 validadas fisicamente no hardware.
- [x] 9/9 testes unitários passando (`tests/test_protocol.py` + `tests/test_backends.py`), incluindo rejeição de macro não autorizada e coleta real de telemetria.
- [x] Compilação limpa Fase 4 `v0.4.0` (RAM: 20,3% — 66.460 B; Flash: 36,6% — 1.223.493 B).
- [x] Auto-reflash via `COM5` → `COM3` (1123,6 kbit/s, hash verificado).
- [x] Companion `v0.4.0` conectado ao vivo em `COM5` (`board=M5Cardputer fw=0.4.0`, 15 macros em 3 páginas).
- [ ] Validação física da Fase 4 com o usuário: `3: MACROS` (páginas, `QWE/ASD`, `MIC MUTE`, apps, hotkeys, hot-reload) e `4: SYSTEM` (subpáginas `1/2` e `2/2`, CPU/GPU/RAM/Disco/Rede/Temp/Top procs).

## Próximos Passos

1. Validar fisicamente a **Fase 4 (Macros + System Monitor)** com o usuário.
2. **Fase 4B — Backend Linux (Pop!_OS 24.04):** implementar `backends/linux/` (PipeWire/PulseAudio, MPRIS D-Bus, `psutil` + `lm-sensors` + GPU, macros compatíveis com Wayland/COSMIC e X11).
3. **Fase 5 — Hermes:** evolução da integração futura do agente pessoal (cotas, agentes, tarefas e notificações).
