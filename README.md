# CardDeck

Central física de controle multimídia, mixer de áudio, macros e monitoramento para **M5Stack Cardputer (ESP32-S3)**, com interface inspirada em equipamentos eletrônicos vintage e terminais fósforo-verde/âmbar (240 × 135 px).

## Estado Atual — Fase 1 (CardDeck Core)

- **Firmware compilado e gravado** no M5Stack Cardputer (`ESP32-S3 QFN56 rev v0.2`, 8 MB Flash).
- **Backup integral de fábrica (8 MB)** salvo localmente e validado por SHA-256 + `esptool verify_flash` (instruções em [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md)).
- **USB Composto (HID + CDC)** ativo no Windows sem drivers adicionais:
  - `HID-compliant consumer control device` (controle multimídia)
  - `HID Keyboard Device` (base pronta para atalhos locais)
  - `USB Serial Device` (CDC para logs, protocolo companion futuro e regravação)
- **Cinco modos navegáveis** com identidade visual retrô em sprite double-buffered (`M5Canvas`, zero flicker):
  - `1: MEDIA` — controle multimídia USB HID funcional com medidor de saída e feedback imediato de teclas
  - `2: MIXER` — interface reservada (Fase 3 — requer serviço companion)
  - `3: MACROS` — grade reservada (Fase 4 — requer configuração local/companion)
  - `4: SYSTEM` — telemetria do PC marcada como `N/A` (Fase 4) + **diagnósticos reais ao vivo do Cardputer** (placa detectada, bateria %/mV, estado USB, brilho e uptime)
  - `5: HERMES` — painel reservado em standby (Fase 5 — sem credenciais ou dados fictícios)
- **Energia para uso em mesa:** ajuste de brilho, redução automática após 90 s, suspensão da tela após 5 min e despertar instantâneo sem disparar comandos acidentais.

## Mapa de Teclas (Fase 1)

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
| `Fn + -` / `Fn + =` (ou `Fn + [` / `]`) | Diminuir / aumentar brilho da tela |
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

- **Fase 1 — CardDeck Core:** concluída em código e gravada (aguardando validação física).
- **Fase 2 — Wireless:** Bluetooth LE HID, pareamento, reconexão e seleção explícita de transporte.
- **Fase 3 — Audio Mixer:** serviço companion em Python (`pycaw` + `pyserial`), protocolo versionado, volume real e mixer por aplicativo.
- **Fase 4 — Macros e System Monitor:** macros por arquivo de configuração local e telemetria real (`psutil`).
- **Fase 5 — Hermes:** integração com painel de agentes, cotas e notificações.
