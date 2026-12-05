# CardDeck — Progresso e Decisões Técnicas

## Estado Atual

- **Fase 1 — CardDeck Core:** concluída e validada fisicamente.
- **Fase 2 — Wireless (BLE HID):** concluída e validada fisicamente.
- **Fase 3 — Audio Mixer & Companion + Arquitetura Multiplataforma:** concluída e validada fisicamente.
- **Fase 4 — Macros, System Monitor e Companion 100% BLE (`v0.4.0`):** concluída e validada fisicamente sem cabo (BLE HID + BLE GATT NUS). Ajuste fino de alguns atalhos de macro (`Alt+Tab`, `Desk </>`, atalho de screenshot) mantido no backlog por solicitação do usuário.
- **Fase 4.5 — CardDeck Remote Display (`v0.5.0`):**
  - Servidor HTTP LAN-only somente leitura (`:47321`) + respondedor de descoberta UDP (`:47322`) embarcados diretamente no `carddeck-companion` (`remote_display.py`), consumindo o mesmo estado compartilhado sem coleta duplicada.
  - Interface web retrô CRT (`web/index.html`, `style.css`, `app.js`) 100% ES5 (`XMLHttpRequest`, zero Flexbox/Grid/CSS vars/fontes externas), modos `OVERVIEW` e `FOLLOW`, tela preta de descanso por software (`Fn+P`), detecção de dados desatualizados, backoff progressivo e recuperação automática.
  - Firmware `v0.5.0` gravado e conectado no M5Cardputer (`COM5`, `RAM: 22,2%`, `Flash: 36,8%`) com atalhos `Fn+O/H/P/I/R` e envio automático de tela (`mode`).
  - Tablet **Genesis GT-1440** provisionado via ADB: **Android 4.2.2 (API 17)**, `armeabi-v7a`, `1280×800`, `758 MB` RAM, Wi-Fi `192.168.0.57`.
  - **APK quiosque mínimo próprio (`tablet/android-kiosk/`, 20,4 KB, `minSdk=17`, zero dependências externas)** compilado localmente, assinado (v1+v2), instalado via ADB e validado ao vivo (`31,9 MB` RAM PSS total, tela cheia real sem barras, descoberta automática UDP `47322`, recuperação offline antes do boot e redescoberta após mudança de IP).
- **Hardware confirmado:** `M5Cardputer` original (`ESP32-S3 QFN56 rev v0.2`, 8 MB Flash GigaDevice QIO, MAC `c0:4e:30:11:83:18`).
- **Backup de fábrica:** `backups/cardputer_factory_8mb.bin` (8.388.608 bytes, não versionado), verificado via SHA-256 e `esptool.py verify_flash`. Guia em `docs/BACKUP_RESTORE.md`.

## Decisões Técnicas Registradas

1. **Firmware único agnóstico de SO (`firmware/`):**
   - `espressif32 @ 7.1.3`, `M5Cardputer @ 1.1.1`, `M5Unified @ 0.3.1`, `M5GFX @ 0.3.1`, `IRremote @ 5.0.0`, `ArduinoJson @ 7.3.1`.
   - Zero lógica específica de SO; mesma imagem opera em Windows e Linux via HID padrão e NDJSON v1.
2. **BLE GATT Companion 100% sem cabo (`ble_link.py` + `ble_hid.cpp`):**
   - NUS criptografado (`6E400001-...`) no mesmo servidor BLE do HID; conexão direta por `BLEDevice` com `use_cached_services=True` no Windows WinRT.
3. **Remote Display embarcado e seguro (`remote_display.py`, `docs/REMOTE_DISPLAY.md`):**
   - Acesso restrito a IPs privados/loopback (`403` fora da LAN), apenas `GET`/`HEAD` (`405` para outros métodos), zero comandos remotos via HTTP e zero credenciais.
   - Descoberta ativa via UDP LAN (`47322`, `CARDDECK_DISCOVER_V1`) porque Android `4.2.2` não resolve mDNS `.local` de forma confiável no navegador/WebView.
   - Tela preta (`Fn+P`) é explicitamente implementada por software (overlay `#000000`), sem prometer controle de backlight/energia do hardware nem expor ADB em rede.

## Testes Realizados

- [x] Backup 8 MB + `esptool verify_flash` (`verify OK`).
- [x] Fases 1, 2, 3 e 4 (incluindo 100% BLE sem cabo) validadas fisicamente no hardware.
- [x] 12/12 testes unitários passando (`test_protocol.py`, `test_backends.py`, `test_remote_display.py`).
- [x] Compilação e gravação limpa `v0.5.0` (`RAM: 22,2%`, `Flash: 36,8%`, hash verificado) + handshake ao vivo `fw=0.5.0`.
- [x] Endpoints HTTP (`:47321`) e descoberta UDP (`:47322`) validados ao vivo.
- [x] Diagnóstico real do tablet Genesis GT-1440 via ADB (`Android 4.2.2 / API 17`, `1280×800`, Wi-Fi na mesma LAN).
- [x] Provisionamento via ADB (`tablet/provision_tablet.ps1`) + APK quiosque próprio (`CardDeckDisplay.apk`, 20,4 KB, 31,9 MB RAM PSS).
- [x] Testes reais no GT-1440: boot com servidor offline + IP antigo (`192.168.0.250`) → descoberta UDP automática (`192.168.0.27:47321`) → recuperação live sem toque; parada e reinício do companion com overlay offline + retorno automático.
- [ ] Validação física com o usuário: controle ao vivo pelo Cardputer (`Fn+O/H/P/I/R`, `1..5`), definição one-time como *Home Launcher* padrão (para auto-start imediato no reboot) e teste de queda/retorno do Wi-Fi.

## Próximos Passos

1. Finalizar provisionamento do **Genesis GT-1440** via ADB (orientação, tela ligada carregando, modo quiosque autônomo / recuperação) e validar todos os testes de resiliência do Remote Display.
2. Reconfigurar atalhos de macro pendentes (`Alt+Tab`, `Desk </>`, screenshot) no backlog do usuário.
3. **Fase 4B — Backend Linux (Pop!_OS 24.04):** implementar `backends/linux/` (PipeWire/PulseAudio, MPRIS D-Bus, `psutil` + `lm-sensors` + GPU, macros compatíveis com Wayland/COSMIC e X11).
4. **Fase 5 — Hermes:** evolução da integração futura do agente pessoal (somente após validação completa do Remote Display).
