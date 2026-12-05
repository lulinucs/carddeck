# CardDeck — Arquitetura do Ecossistema

O **CardDeck** é uma plataforma modular e local-first composta por quatro modalidades que compartilham um único backend central, o mesmo cache de telemetria e o mesmo estado em tempo real — sem duplicar coletores nem exigir nuvem.

## 1. Os Quatro Componentes

1. **CardDeck Companion (`companion/carddeck_companion/`):**
   - Serviço Python executado na sessão do usuário no PC.
   - Coleta estado do SO em threads desacopladas (telemetria em cadências escalonadas, mídia SMTC em thread MTA dedicada, mixer de áudio thread-safe).
   - Expõe servidor HTTP LAN-only (`:47321`), descoberta UDP (`:47322`), Mouse Bridge TCP (`:47323`, opcional) e Pocket Remote TCP (`:47324`, permissão por dispositivo).
   - Gerencia identidades individuais, pareamento por PIN, preferências por aparelho e revogação via `DeviceRegistry`.
2. **CardDeck Studio (`/` + `tablet/android-kiosk/`):**
   - Interface web ES5 otimizada para WebKit legado (`Android 4.2.2`, API 17) hospedada em um APK quiosque Java puro de `28,4 KB` (`com.carddeck.display`).
   - Inclui descoberta UDP, recuperação automática pós-queda/mudança de IP, **Mouse Bridge** (`PC → Tablet` com cursor nativo em `Canvas`) e gestão de bateria/backlight físico.
3. **CardDeck Pocket (`/pocket` + `pocket/android-pocket/`):**
   - Interface web mobile-first isolada do WebKit legado, hospedada em um aplicativo Android convencional Java puro de `32,5 KB` (`com.carddeck.pocket`, `minSdk=21`, `targetSdk=34`).
   - Compartilha `ServerDiscovery.java` com o Studio e adiciona **Pocket Remote** (`Smartphone → PC`, touchpad virtual + teclado remoto Unicode).
4. **CardDeck Physical (`firmware/`):**
   - Firmware único e agnóstico de SO para o **M5Stack Cardputer (ESP32-S3)** operando como periférico opcional e independente via **USB HID/CDC** e **BLE HID/GATT** usando o protocolo NDJSON v1 ([PROTOCOL.md](PROTOCOL.md)).

## 2. Separação de Backends por SO

| Subsistema | Windows (`backends/windows/`) | Linux / Pop!_OS 24.04 (`backends/linux/`) |
| --- | --- | --- |
| **Áudio (Master + por App)** | `pycaw` (`IAudioEndpointVolume` + `ISimpleAudioVolume`) — **Validado** | PipeWire / PulseAudio — **Scaffold preparado (não validado)** |
| **Metadados & Mídia** | WinRT SMTC (thread MTA dedicada + Pillow JPEG) — **Validado** | MPRIS2 sobre D-Bus — **Scaffold preparado (não validado)** |
| **Telemetria** | `psutil` + `NtQuerySystemInformation` + `nvml.dll` — **Validado** | `psutil` + `lm-sensors` + sysfs/GPU — **Planejado** |
| **Macros** | Win32 / `subprocess` autorizado / atalhos locais — **Validado** | Wayland (`xdg-open`, `loginctl`) / X11 — **Planejado** |
| **Mouse Bridge (Captura)** | Win32 `RegisterHotKey` + `WH_MOUSE_LL` (ativo sob demanda) — **Validado** | Scaffold documentando X11 vs. Wayland (`libei`) — **Não validado** |
| **Pocket Remote (Injeção)** | Win32 `user32.SendInput` + `KEYEVENTF_UNICODE` — **Validado** | Scaffold documentando `xdg-desktop-portal` / `libei` / XTest — **Não validado** |
| **Descoberta Serial USB CDC** | `VID_303A&PID_1001&MI_01` (`COMx`) — **Validado** | `VID_303A&PID_1001` interface `:1.1` (`/dev/ttyACM*`) — **Implementado (não validado em Linux)** |

## 3. Convivência e Arbitragem entre Mouse Bridge e Pocket Remote

- **Mouse Bridge (`PC → Tablet`, TCP `:47323`):** captura o mouse físico do PC sob demanda (`Ctrl + Alt + G`) e envia coordenadas normalizadas ao Genesis, que desenha o cursor em uma `View` nativa e despacha `MotionEvent` localmente na `WebView`.
- **Pocket Remote (`Smartphone → PC`, TCP `:47324`):** recebe deltas relativos, cliques, scroll e teclado Unicode do smartphone autorizado e injeta no Windows via `SendInput`.
- **Proteção contra loops e disputas:**
  1. Todo evento `SendInput` do Pocket Remote carrega `dwExtraInfo = 0x4344504B`; o hook `WH_MOUSE_LL` do Mouse Bridge ignora `LLMHF_INJECTED` e esse marcador.
  2. Enquanto o Mouse Bridge está capturado no Genesis, o Pocket Remote bloqueia eventos de mouse (`BUSY`) e solta qualquer botão pressionado.
  3. Apenas um smartphone detém o lock de entrada remota por vez; desconexão, pausa do app, timeout de heartbeat ou revogação acionam `release_all()`.
