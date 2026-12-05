# CardDeck — Arquitetura Multiplataforma

O **CardDeck** foi projetado com **separação estrita entre o firmware embarcado e os sistemas operacionais do host** (Windows e Linux, com foco especial em **Pop!_OS 24.04**).

## Princípios Arquiteturais

1. **Firmware único e agnóstico de SO (`firmware/`):**
   - O M5Stack Cardputer não sabe e não precisa saber se está conectado ao Windows ou ao Linux.
   - Comandos multimídia básicos usam padrões universais **USB HID** e **Bluetooth LE HID (HOGP)**, funcionando sem software adicional em ambos os sistemas.
   - Recursos avançados (mixer por aplicativo, metadados de reprodução, macros autorizadas, telemetria e Hermes) usam o protocolo **NDJSON v1** idêntico em todas as plataformas ([docs/PROTOCOL.md](PROTOCOL.md)).

2. **Serviço Companion em camadas (`companion/carddeck_companion/`):**
   - **Camada comum (agnóstica de SO):**
     - `protocol.py`: serialização, validação e sanitização ASCII do protocolo v1.
     - `serial_link.py`: autodetecção multiplataforma da interface TinyUSB CDC (`VID 303A:1001`, `MI_01` no Windows e `:1.1` / `/dev/ttyACM*` no Linux), reconexão automática e leitura não-bloqueante.
     - `ble_link.py`: transporte bidirecional **BLE GATT Companion (NUS)** via `bleak` (WinRT no Windows + BlueZ no Linux), ativado automaticamente quando o cabo USB é desconectado — zero Wi-Fi, IP ou DNS.
     - `service.py`: loop principal, troca automática USB CDC ↔ BLE GATT, polling, difusão de estado e despacho de comandos para o backend ativo.
     - `backends/base.py`: contratos abstratos (`AudioBackend`, `MediaBackend`, `MacroBackend`, `TelemetryBackend`, `PlatformBackend`) e persistência compartilhada (`FavoritesStore`).
     - `backends/__init__.py`: detecção automática de plataforma (`create_backend`) baseada em `sys.platform`.
   - **Backends específicos por SO (`backends/windows/` e `backends/linux/`):**
     - Implementam os mesmos contratos e produzem exatamente o mesmo schema do protocolo v1.
     - Quando um recurso ou sensor não está disponível na plataforma ou sessão gráfica, retornam indisponibilidade explícita (`-1`, `None` ou `NONE`) — nunca valores inventados.

## Matriz de Backends por Plataforma

| Subsistema | Windows (`backends/windows/`) | Linux / Pop!_OS 24.04 (`backends/linux/`) |
| --- | --- | --- |
| **Áudio (Master + por App)** | `pycaw` (`IAudioEndpointVolume` + `ISimpleAudioVolume` via COM) — **Implementado** | PipeWire / PulseAudio (`wpctl` / `pactl` / `pulsectl`) — **Planejado** |
| **Metadados de Mídia** | Windows SMTC (`winrt-Windows.Media.Control`) — **Implementado** | MPRIS2 sobre D-Bus (`org.mpris.MediaPlayer2.*`) — **Planejado** |
| **Telemetria (Fase 4)** | `psutil` + APIs/ferramentas de GPU/sensores disponíveis (ex.: `nvidia-smi`) | `psutil` + `lm-sensors` + ferramentas de GPU (`nvidia-smi`, `sysfs` AMD/Intel) |
| **Macros & Controle de Janelas (Fase 4)** | Win32 / `subprocess` autorizado / atalhos locais | Compatível com **Wayland (COSMIC/GNOME)** e **X11**, respeitando limitações de segurança de cada sessão |
| **Descoberta Serial USB CDC** | `VID_303A&PID_1001&MI_01` (`COMx`) — **Implementado** | `VID_303A&PID_1001` interface `:1.1` (`/dev/ttyACM*`) — **Implementado** |

## Considerações de Wayland vs X11 no Linux (Pop!_OS 24.04)

O backend Linux detecta automaticamente a sessão gráfica (`XDG_SESSION_TYPE` / `WAYLAND_DISPLAY` / `DISPLAY`):

- **Ações independentes de compositor** (abrir apps/URLs via `xdg-open`, executar scripts locais autorizados, controle de áudio PipeWire, bloqueio via `loginctl lock-session`, controle de microfone via PipeWire) funcionam igualmente em Wayland (COSMIC/GNOME) e X11.
- **Atalhos de teclado globais:** em Wayland, compositores bloqueiam injeção arbitrária de teclas por aplicativos comuns; o CardDeck aproveita o **teclado HID físico nativo (USB/BLE HID)** do próprio Cardputer para atalhos convencionais, alternância de janelas e workspaces sem depender de gambiarras no Wayland.
- **Alternância de janelas / screenshots / automação de janela:** respeita as APIs disponíveis do ambiente (`xdg-desktop-portal`, utilitários COSMIC/GNOME no Wayland ou `xdotool`/`wmctrl` no X11), reportando claramente quando uma ação específica não for suportada na sessão atual.
