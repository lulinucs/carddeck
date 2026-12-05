# CardDeck

Central física **multiplataforma (Windows e Linux / Pop!_OS 24.04)** de controle multimídia, mixer de áudio, macros e monitoramento para **M5Stack Cardputer (ESP32-S3)**, com firmware único agnóstico de SO e interface retrô fósforo-verde/âmbar (240 × 135 px).

## Estado Atual — Fase 3 validada + Arquitetura Multiplataforma (`v0.3.0`)

- **Fases 1, 2 e 3 validadas fisicamente** no M5Stack Cardputer (`M5Cardputer` original, ESP32-S3 QFN56 rev v0.2, 8 MB Flash).
- **Backup integral de fábrica (8 MB)** salvo localmente e validado por SHA-256 + `esptool verify_flash` (instruções em [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md)).
- **Firmware único independente de SO (`firmware/`):**
  - Comunicação HID padrão (**USB HID** e **Bluetooth LE HID**) e protocolo bidirecional **NDJSON v1** idêntico entre Windows e Linux ([docs/PROTOCOL.md](docs/PROTOCOL.md)).
- **Serviço Companion multiplataforma (`companion/`):**
  - Camada comum (protocolo v1, descoberta/reconexão serial USB CDC Windows + Linux, loop de serviço e favoritos) + backends por SO com detecção automática ([docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)).
  - **Backend Windows (ativo):** `pycaw` para volume geral + mixer por aplicativo, `winrt-Windows.Media.Control` (SMTC) para Now Playing.
  - **Backend Linux / Pop!_OS 24.04 (arquitetura pronta):** detecção de sessão Wayland/X11 e contratos preparados para PipeWire/PulseAudio, MPRIS via D-Bus, `psutil`/`lm-sensors`/GPU e macros compatíveis com Wayland e X11.
- **Seleção explícita de transporte HID (`Fn + T` ou `Fn + B`):**
  - `USB HID` (padrão) ou `BLE HID` (`CardDeck`, bonding seguro com reconexão automática e remoção via `Fn + X` 2×), sem duplicação de comandos.
- **Cinco modos navegáveis** (sprite double-buffered 240 × 135, verde fósforo + âmbar):
  - `1: MEDIA` — controle multimídia HID + **volume real do sistema** + **música, artista, app e estado de reprodução ao vivo** (quando conectado ao companion)
  - `2: MIXER` — **mixer interativo ao vivo** do volume geral e de cada aplicativo com áudio ativo, com barras segmentadas, porcentagens reais, mute individual e favoritos fixados (`*`)
  - `3: MACROS` — grade reservada (Fase 4 — requer configuração local)
  - `4: SYSTEM` — telemetria do host marcada como `N/A` (Fase 4) + diagnósticos reais ao vivo do Cardputer (`HW`, bateria, transporte, BLE bonds, `PC:OK/--`, brilho e uptime)
  - `5: HERMES` — painel reservado em standby (Fase 5 — sem credenciais ou dados fictícios)

## Mapa de Teclas (Fase 3)

| Tecla | Função |
| --- | --- |
| `1` – `5` | Alterna entre `MEDIA`, `MIXER`, `MACROS`, `SYSTEM` e `HERMES` |
| `Tab` / `Fn + ,` / `Fn + /` | Próximo / modo anterior |
| `Q` / `W` | Volume - / + (em `MEDIA`: HID geral com repetição; em `MIXER`: volume real do canal selecionado) |
| `A` / `D` | Em `MEDIA`: faixa anterior / próxima; em `MIXER`: sobe / desce na lista de apps |
| `;` / `.` (ou `Fn + ;` / `Fn + .`) | Sobe / desce seleção na lista do `MIXER` |
| `Espaço` | Play / Pause |
| `M` | Mute / Unmute (em `MEDIA`: geral; em `MIXER`: canal selecionado) |
| `F` (ou `Enter` no `MIXER`) | Fixar / desfixar aplicativo favorito (`*`) no topo do mixer |
| `R` | Forçar sincronização imediata com o companion |
| `` ` `` (Esc) / `Fn + \`` / `Del` | Voltar para `MEDIA` |
| `Fn + T` (ou `Fn + B`) | Alternar transporte HID ativo (`USB` ↔ `BLE`, salvo na NVS) |
| `Fn + X` (2× em até 4 s) | Remover todos os pareamentos BLE salvos |
| `Fn + -` / `Fn + =` (ou `Fn + [` / `]`) | Diminuir / aumentar brilho da tela (salvo na NVS) |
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
- **Fase 3 — Audio Mixer & Companion (Windows) + Arquitetura Multiplataforma:** concluída e validada fisicamente (`v0.3.0`).
- **Fase 4 — Macros e System Monitor (Windows):** macros autorizadas via arquivo de configuração local (múltiplas páginas) e telemetria real (`psutil` + sensores/GPU disponíveis), sobre a interface de backends multiplataforma.
- **Fase 4B — Backend Linux (Pop!_OS 24.04 / Wayland & X11):** implementação completa de `backends/linux/` (PipeWire/PulseAudio, MPRIS D-Bus, `psutil` + `lm-sensors` + GPU e macros respeitando Wayland/X11), mantendo o mesmo protocolo v1 e firmware único.
- **Fase 5 — Hermes:** integração com painel de agentes, cotas e notificações.
