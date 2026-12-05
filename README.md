# CardDeck

Central física de controle multimídia, mixer de áudio, macros e monitoramento para **M5Stack Cardputer (ESP32-S3)**, com interface inspirada em equipamentos eletrônicos vintage e terminais fósforo-verde/âmbar (240 × 135 px).

## Estado Atual — Fase 2 (Wireless / BLE HID — `v0.2.0`)

- **Fase 1 (CardDeck Core) validada fisicamente** e **Fase 2 (Wireless) gravada** no M5Stack Cardputer (`ESP32-S3 QFN56 rev v0.2`, 8 MB Flash).
- **Backup integral de fábrica (8 MB)** salvo localmente e validado por SHA-256 + `esptool verify_flash` (instruções em [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md)).
- **Seleção explícita de transporte (USB HID vs Bluetooth LE HID):**
  - `USB HID` (padrão): dispositivo composto (`HID Consumer Control` + `HID Keyboard` + `USB CDC`) sem drivers adicionais; advertising BLE desligado para evitar comandos duplicados e economizar bateria.
  - `BLE HID` (`Fn + T` ou `Fn + B`): perfil HOGP seguro (`CardDeck`) com Consumer Control + Keyboard + Battery Service (`0x180F`), bonding persistente (IRK/LTK) para reconexão automática no Windows e remoção de pareamentos via `Fn + X` (confirmação em 2 passos). Em modo BLE, comandos USB HID ficam silenciados mesmo carregando no cabo.
- **Persistência em NVS (`Preferences`):** transporte ativo e nível de brilho são salvos na flash e restaurados automaticamente ao reiniciar.
- **Cinco modos navegáveis** com identidade visual retrô em sprite double-buffered (`M5Canvas`, zero flicker):
  - `1: MEDIA` — controle multimídia via USB HID ou BLE HID, medidor de saída e feedback imediato
  - `2: MIXER` — interface reservada (Fase 3 — requer serviço companion)
  - `3: MACROS` — grade reservada (Fase 4 — requer configuração local/companion)
  - `4: SYSTEM` — telemetria do PC marcada como `N/A` (Fase 4) + **diagnósticos reais ao vivo** (placa, bateria %/mV, transporte ativo, estado BLE + contagem de bonds, brilho e uptime)
  - `5: HERMES` — painel reservado em standby (Fase 5 — sem credenciais ou dados fictícios)
- **Energia para uso em mesa:** ajuste de brilho persistido, redução automática após 90 s, suspensão da tela após 5 min e despertar instantâneo sem disparar comandos acidentais.

## Mapa de Teclas (Fase 2)

| Tecla | Função |
| --- | --- |
| `1` – `5` | Alterna entre `MEDIA`, `MIXER`, `MACROS`, `SYSTEM` e `HERMES` |
| `Tab` / `Fn + ,` / `Fn + /` | Próximo / modo anterior |
| `Q` / `W` | Diminuir / aumentar volume (com repetição controlada ao segurar) |
| `A` / `D` | Faixa anterior / próxima faixa |
| `Espaço` | Play / Pause |
| `M` | Mute / Unmute |
| `` ` `` (Esc) / `Fn + \`` / `Del` | Voltar para `MEDIA` |
| `Enter` | Confirmar / verificar status |
| `Fn + T` (ou `Fn + B`) | Alternar transporte ativo (`USB` ↔ `BLE`, salvo na NVS) |
| `Fn + X` (2× em até 4 s) | Remover todos os pareamentos BLE salvos |
| `Fn + -` / `Fn + =` (ou `Fn + [` / `]`) | Diminuir / aumentar brilho da tela (salvo na NVS) |
| Botão lateral `G0` | Desperta a tela ou alterna entre `MEDIA` e `SYSTEM` |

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
- **Fase 2 — Wireless:** implementada e gravada (`v0.2.0` — aguardando validação física de pareamento/reconexão BLE).
- **Fase 3 — Audio Mixer:** serviço companion em Python (`pycaw` + `pyserial`), protocolo versionado, volume real e mixer por aplicativo.
- **Fase 4 — Macros e System Monitor:** macros por arquivo de configuração local e telemetria real (`psutil`).
- **Fase 5 — Hermes:** integração com painel de agentes, cotas e notificações.
