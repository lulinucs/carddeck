# CardDeck

Central física de controle multimídia, mixer de áudio, macros e monitoramento para **M5Stack Cardputer (ESP32-S3)**, com interface inspirada em equipamentos eletrônicos vintage e terminais fósforo-verde/âmbar (240 × 135 px).

## Estado Atual — Fase 3 (Audio Mixer & Companion — `v0.3.0`)

- **Fases 1 e 2 validadas fisicamente** e **Fase 3 (`v0.3.0`) gravada e conectada ao serviço companion** no M5Stack Cardputer (`M5Cardputer` original, ESP32-S3 QFN56 rev v0.2, 8 MB Flash).
- **Backup integral de fábrica (8 MB)** salvo localmente e validado por SHA-256 + `esptool verify_flash` (instruções em [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md)).
- **Serviço Companion para Windows (`companion/`):**
  - Python leve com ambiente virtual isolado (`pycaw`, `pyserial`, `winrt-Windows.Media.Control`).
  - Comunicação bidirecional versionada **NDJSON v1** sobre USB CDC ([docs/PROTOCOL.md](docs/PROTOCOL.md)), com autodetecção da porta (`VID_303A&PID_1001&MI_01`), reconexão automática e timeout de segurança (6 s).
  - Volume geral real + lista dinâmica de aplicativos com sessões de áudio no Windows (agrupados por processo) + favoritos fixáveis em [config/mixer_favorites.json](config/mixer_favorites.json) + metadados reais de reprodução (Windows SMTC).
- **Seleção explícita de transporte HID (`Fn + T` ou `Fn + B`):**
  - `USB HID` (padrão) ou `BLE HID` (`CardDeck`, bonding seguro com reconexão automática e remoção via `Fn + X` 2×), sem duplicação de comandos.
- **Cinco modos navegáveis** (sprite double-buffered 240 × 135, verde fósforo + âmbar):
  - `1: MEDIA` — controle multimídia HID + **volume real do Windows** + **música, artista, app e estado de reprodução ao vivo** (quando conectado ao companion)
  - `2: MIXER` — **mixer interativo ao vivo** do volume geral e de cada aplicativo do Windows, com barras segmentadas, porcentagens reais, mute individual e favoritos fixados (`*`)
  - `3: MACROS` — grade reservada (Fase 4 — requer configuração local)
  - `4: SYSTEM` — telemetria do PC marcada como `N/A` (Fase 4) + diagnósticos reais ao vivo do Cardputer (`HW`, bateria, transporte, BLE bonds, `PC:OK/--`, brilho e uptime)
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
├── firmware/           # Projeto PlatformIO (C++ / Arduino ESP32 / M5Cardputer / M5GFX)
│   ├── platformio.ini
│   └── src/
│       ├── main.cpp
│       ├── core/       # Configurações e estado global da aplicação
│       ├── hardware/   # Inicialização da placa, bateria, energia e scanner/keymap 4x14
│       ├── comms/      # Transporte USB HID + CDC isolado
│       └── ui/         # Paleta retrô, renderizador double-buffered e telas dos 5 modos
├── companion/          # Reservado para o serviço Python Windows (Fase 3+)
├── config/             # Reservado para perfis/macros locais (Fase 4+)
├── docs/               # Documentação técnica e guia de backup/restauração
├── tests/              # Reservado para testes automatizados
├── backups/            # Apenas checksums versionados (binários ignorados no Git)
└── PROGRESS.md         # Registro de decisões, progresso e próximos passos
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
- **Fase 2 — Wireless:** concluída e validada fisicamente.
- **Fase 3 — Audio Mixer:** implementada, gravada e handshake USB CDC validado (`v0.3.0` — aguardando validação física do mixer/now-playing).
- **Fase 4 — Macros e System Monitor:** macros por arquivo de configuração local e telemetria real (`psutil`).
- **Fase 5 — Hermes:** integração com painel de agentes, cotas e notificações.
