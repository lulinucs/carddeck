# CardDeck

Central física **multiplataforma (Windows e Linux / Pop!_OS 24.04)** de controle multimídia, mixer de áudio, macros e monitoramento para **M5Stack Cardputer (ESP32-S3)**, com firmware único agnóstico de SO e interface retrô fósforo-verde/âmbar (240 × 135 px).

## Estado Atual — Remote Display (`v0.5.0`) + Fases 1–4 Validadas

- **Fases 1, 2, 3 e 4 validadas fisicamente** (incluindo controle 100% sem fio via **BLE HID + BLE GATT NUS**).
- **CardDeck Remote Display (`v0.5.0`):** servidor HTTP leve somente leitura (`:47321`) + descoberta automática UDP em LAN (`:47322`) embarcados no mesmo companion, exibindo estado multimídia, mixer, macros, telemetria e standby do Hermes em tablet Android legado (**Genesis GT-1440**, Android `4.2.2` / API 17, `1280×800`), controlado exclusivamente pelo Cardputer (`Fn+O/H/P/I/R`). Veja [docs/REMOTE_DISPLAY.md](docs/REMOTE_DISPLAY.md).
- **Backup integral de fábrica (8 MB)** salvo localmente e validado por SHA-256 + `esptool verify_flash` (instruções em [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md)).
- **Firmware único independente de SO (`firmware/`):**
  - Comunicação HID padrão (**USB HID** e **Bluetooth LE HID**) e protocolo bidirecional **NDJSON v1** operando automaticamente sobre **USB CDC** (com cabo) **e BLE GATT criptografado** (100% sem cabo, sem Wi-Fi/IP/DNS) — idêntico entre Windows e Linux ([docs/PROTOCOL.md](docs/PROTOCOL.md)).
- **Serviço Companion multiplataforma (`companion/`):**
  - Camada comum + backends por SO com detecção automática ([docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).
  - **Backend Windows (completo Fases 3+4):** `pycaw` (áudio + mic mute), WinRT `SMTC` (Now Playing), Win32 macros autorizadas em [config/macros.json](config/macros.json) (com hot-reload, zero execução arbitrária) e telemetria real (`psutil` + `nvidia-smi`).
  - **Backend Linux / Pop!_OS 24.04 (arquitetura pronta — Fase 4B):** detecção de sessão Wayland/X11 e contratos preparados para PipeWire/PulseAudio, MPRIS D-Bus, `psutil`/`lm-sensors`/GPU e macros compatíveis com Wayland/X11.
- **Seleção explícita de transporte HID (`Fn + T` ou `Fn + B`):**
  - `USB HID` (padrão) ou `BLE HID` (`CardDeck`, bonding seguro com reconexão automática e remoção via `Fn + X` 2×), sem duplicação de comandos.
- **Cinco modos navegáveis** (sprite double-buffered 240 × 135, verde fósforo + âmbar):
  - `1: MEDIA` — controle multimídia HID + volume real + música, artista, app e estado de reprodução ao vivo
  - `2: MIXER` — mixer interativo ao vivo do volume geral e por aplicativo com mute individual e favoritos fixados (`*`)
  - `3: MACROS` — **Stream Deck 2×3 multi-página** personalizável em [config/macros.json](config/macros.json) sem recompilar (gatilhos diretos `Q/W/E` e `A/S/D`, troca de páginas `[`/`]`/`Espaço`, confirmação ao vivo)
  - `4: SYSTEM` — **monitor de sistema ao vivo em 2 subpáginas** (`1/2`: medidores CPU/GPU/RAM/Disco + Temp/Rede/Uptime; `2/2`: Top 4 processos + diagnósticos reais do Cardputer; `A/D/Espaço` alterna)
  - `5: HERMES` — painel reservado em standby (Fase 5 — sem credenciais ou dados fictícios)

## Mapa de Teclas (Fase 4)

| Tecla | Função |
| --- | --- |
| `1` – `5` | Alterna entre `MEDIA`, `MIXER`, `MACROS`, `SYSTEM` e `HERMES` |
| `Tab` / `Fn + ,` / `Fn + /` | Próximo / modo anterior |
| `Q` / `W` | `MEDIA`: volume HID (repetição); `MIXER`: volume do canal; `MACROS`: slots `01`/`02` |
| `E` / `S` | `MACROS`: slots `03` / `05` |
| `A` / `D` | `MEDIA`: faixa ant/próx; `MIXER`: seleção; `MACROS`: slots `04`/`06`; `SYSTEM`: subpágina `1/2`↔`2/2` |
| `;` / `.` (ou `[` / `]`) | `MIXER`: seleção; `MACROS`: página anterior / próxima; `SYSTEM`: alternar subpágina |
| `Espaço` | `MEDIA`: Play/Pause; `MACROS`: próxima página; `SYSTEM`: alternar subpágina |
| `M` | Mute / Unmute (em `MEDIA`: geral; em `MIXER`: canal selecionado) |
| `F` (ou `Enter` no `MIXER`) | Fixar / desfixar aplicativo favorito (`*`) no topo do mixer |
| `R` | Recarregar / sincronizar estado e macros com o companion |
| `` ` `` (Esc) / `Fn + \`` / `Del` | Voltar para `MEDIA` |
| `Fn + T` (ou `Fn + B`) | Alternar transporte HID ativo (`USB` ↔ `BLE`, salvo na NVS) |
| `Fn + X` (2× em até 4 s) | Remover todos os pareamentos BLE salvos |
| `Fn + -` / `Fn + =` (ou `Fn + [` / `]`) | Diminuir / aumentar brilho da tela (salvo na NVS) |
| `Fn + O` / `Fn + H` | Remote Display: alternar `OVERVIEW` ↔ `FOLLOW` / voltar para `OVERVIEW` |
| `Fn + P` | Remote Display: ligar/desligar tela preta de descanso por software |
| `Fn + I` / `Fn + R` | Remote Display: alternar detalhes extras / forçar atualização |
| Botão lateral `G0` | Desperta a tela ou alterna entre `MEDIA` e `SYSTEM` |

## Serviço Companion (Windows)

```powershell
# Executar em primeiro plano (ver logs):
.\companion\run.ps1

# Executar discretamente em segundo plano:
.\companion\run.ps1 -Background
```

## Estrutura do Repositório

```text
CardDeck/
├── firmware/                   # Firmware único e agnóstico de SO (PlatformIO / C++ / M5Cardputer)
│   ├── platformio.ini
│   └── src/
│       ├── main.cpp
│       ├── core/               # Configurações, persistência NVS e estado global
│       ├── hardware/           # Placa, bateria, energia e scanner/keymap 4x14
│       ├── comms/              # USB HID + CDC, BLE HID e cliente NDJSON v1
│       └── ui/                 # Tema retrô, renderizador double-buffered e telas dos 5 modos
├── companion/                  # Serviço Companion Python multiplataforma
│   ├── requirements.txt        # Dependências comuns + marcadores por plataforma
│   ├── run.ps1                 # Lançador Windows (primeiro ou segundo plano)
│   └── carddeck_companion/
│       ├── protocol.py         # Protocolo NDJSON v1 (idêntico entre SOs)
│       ├── serial_link.py      # Autodetecção USB CDC (Windows COMx + Linux /dev/ttyACM*)
│       ├── service.py          # Loop comum agnóstico de SO
│       └── backends/
│           ├── __init__.py     # Detecção automática de plataforma
│           ├── base.py         # Interfaces comuns + FavoritesStore
│           ├── windows/        # pycaw + SMTC (+ macros/telemetria na Fase 4)
│           └── linux/          # Scaffold Pop!_OS 24.04 (PipeWire, MPRIS, Wayland/X11)
├── config/                     # Favoritos do mixer e configurações locais de macros
├── docs/                       # ARCHITECTURE.md, PROTOCOL.md e BACKUP_RESTORE.md
├── tests/                      # Testes unitários do protocolo e backends
├── backups/                    # Apenas checksums versionados (binários ignorados no Git)
└── PROGRESS.md                 # Registro de decisões, progresso e próximos passos
```

## Compilação e Gravação

```powershell
cd firmware
& "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" run
& "$env:USERPROFILE\.platformio\penv\Scripts\pio.exe" run -t upload
```

> **Nota sobre regravação com USB HID ativo:** O firmware mantém o canal USB CDC habilitado (`ARDUINO_USB_CDC_ON_BOOT=1`). Caso o reset automático via porta serial não entre no bootloader, segure `G0` (BOOT), pressione `RST` e solte `G0` antes de executar o upload. Veja também [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md).

## Roadmap

- **Fase 1 — CardDeck Core:** concluída e validada fisicamente.
- **Fase 2 — Wireless (BLE HID):** concluída e validada fisicamente.
- **Fase 3 — Audio Mixer & Companion + Arquitetura Multiplataforma:** concluída e validada fisicamente.
- **Fase 4 — Macros, System Monitor e Companion 100% BLE:** concluída e validada sem cabo (ajuste fino de alguns atalhos de macros registrado no backlog).
- **Fase 4.5 — CardDeck Remote Display (`v0.5.0`):** servidor HTTP LAN-only embarcado + descoberta UDP + interface ES5 retrô + controle pelo Cardputer + provisionamento do tablet Genesis GT-1440 via ADB.
- **Fase 4B — Backend Linux (Pop!_OS 24.04 / Wayland & X11):** implementação completa de `backends/linux/` (PipeWire/PulseAudio, MPRIS D-Bus, `psutil` + `lm-sensors` + GPU e macros respeitando Wayland/X11), mantendo o mesmo protocolo v1 e firmware único.
- **Fase 5 — Hermes:** integração com painel de agentes, cotas e notificações.
