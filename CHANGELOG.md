# Changelog — CardDeck

## [0.6.1] — 2026-12-05 (Mouse Bridge Nativo — Etapa 1: Atalho Manual MVP)

### Mouse Bridge Nativo (opcional, desativado por padrão)
- Adicionada captura de mouse isolada por plataforma (`MouseCaptureBackend`):
  - **Windows** (`backends/windows/mouse_capture.py`): `RegisterHotKey` com fallback automático (`Ctrl+Alt+G` para alternar, `Ctrl+Alt+Esc` emergência — zero custo quando inativo), hook `WH_MOUSE_LL` instalado somente durante a captura (evita cliques acidentais no desktop e restaura posição original), detecção de suspensão (`WM_POWERBROADCAST`) e liberação garantida ao encerrar processo.
  - **Linux** (`backends/linux/mouse_capture.py`): scaffold preparado documentando restrições de X11 vs. Wayland (`xdg-desktop-portal` / `libei`, não validado em Linux).
- Canal TCP persistente dedicado (`TCP_NODELAY=1`, porta `47323`, somente LAN) autenticado com o token provisionado (`AUTH <token>`), coalescência de movimentos (`30 Hz`, configurável `15..60 Hz`), cliques imediatos e ordenados, heartbeat bidirecional (`1 s` / timeout `2,5 s`) e endpoint de diagnóstico `/api/mouse_bridge`.
- APK quiosque `v0.6.1` (`24,4 KB`, `31,4 MB` RAM PSS): `CursorOverlayView.java` (sem permissão `SYSTEM_ALERT_WINDOW`, invalidação parcial sem redesenhar WebView, oculto quando inativo) + `MouseBridgeClient.java` (despacho local de `MotionEvent` dentro da `WebView`, zero injeção global).
- 4 novos testes unitários em `tests/test_mouse_bridge.py` (`20/20` passando) e documentação em [docs/MOUSE_BRIDGE.md](docs/MOUSE_BRIDGE.md).

## [0.6.0] — 2026-12-05 (Consolidação, Desempenho, Independência do Cardputer e Serviço Permanente)

### Mudança de Paradigma e Independência
- **PC ↔ Companion ↔ Tablet Genesis** passa a ser o fluxo principal; o M5Stack Cardputer permanece totalmente suportado como periférico opcional e independente.
- Adicionadas flags `--no-ble` / `--disable-bluetooth` e `--no-cardputer` no companion.
- Backoff progressivo na descoberta USB (`2s → 8s`) e BLE (`2s → 15s`) quando o Cardputer está ausente.
- Removida a tela/widget **Hermes** da navegação do Cardputer (`1:MED`, `2:MIX`, `3:MAC`, `4:SYS`) e do Remote Display (mantida no roadmap para a próxima sprint).

### Auditoria e Otimização de Desempenho
- Substituído `psutil.process_iter()` (~1.973 ms) por chamada única `NtQuerySystemInformation(SystemProcessInformation)` (~22 ms — **~88× mais rápido**).
- Substituído `nvidia-smi` subprocess (~112,6 ms) por leitura direta via `nvml.dll` (~5 ms — **~20× mais rápido**, com fallback automático para `nvidia-smi`).
- Desacopladas threads independentes para telemetria (cadências escalonadas: CPU/RAM/Rede 2 s, GPU 3 s, Processos 4 s, Disco 15 s) e mídia SMTC (0,8 s + wake imediato após comando), eliminando totalmente bloqueios sobre comandos de volume e mídia.
- Separação entre polling de volume master (`0,1 ms`) e listagem de sessões de áudio com cache PID→nome.

### Remote Display Interativo Touch-First (`1280 × 800`, Android 4.2.2)
- Interface interativa projetada para touchscreen legado (botões grandes, feedback visual imediato, zero swipe/drag/sliders/rolagem por gesto):
  - **Overview 2×2** com 4 widgets clicáveis (`Media Deck`, `System Monitor`, `Audio Mixer`, `Macros`).
  - **Media Deck detalhado:** capa do álbum em cache (`/api/artwork`), álbum, barra de progresso, volume master e 6 botões grandes (`PREV`, `PLAY/PAUSE`, `NEXT`, `VOL -5%`, `MUTE`, `VOL +5%`) com controle direto via WinRT SMTC / Win32.
  - **Audio Mixer detalhado:** Master + apps paginados (4 por página, ordem estável sem pulo de botões durante interação, `-5%`, `+5%`, `MUTE`).
  - **System Monitor tela cheia:** CPU, GPU, RAM, Disco, Rede, Temperaturas, Uptime e Top 8 processos.
  - **Macros tela cheia:** grade paginada 2×3 com execução direta no companion e **modal de confirmação explícita** (validada também no servidor) para ações disruptivas como `LOCK PC`.
- **Temas DARK (CRT) e LIGHT (LCD industrial anti-reflexo)** com troca instantânea sem recarregar e persistência em `config/display_prefs.json`, além de atalho `Fn + L` no Cardputer.
- Blackout por software dispensável com toque simples no tablet mesmo sem Cardputer.

### Segurança HTTP e APK Quiosque v0.6.0
- Endpoint `POST /api/cmd` restrito à LAN, lista explícita de ações, validação estrita de parâmetros, rate limiting por IP, proteção anti-CSRF (`X-CardDeck-Requested-With` + `Origin`/`Referer`) e autenticação via token provisionado por USB ADB (`config/remote_token.local.json`) trocado por cookie de sessão `HttpOnly` (nunca exposto no HTML/JS).
- APK `CardDeckDisplay.apk` (`20,4 KB`, `minSdk=17`, zero dependências) atualizado para permitir toques simples no WebView e enviar `X-CardDeck-Token` no carregamento inicial.

### Instalação Permanente e Gerenciamento
- Controle de instância única (`CreateMutexW` no Windows, `flock` no Linux) e logs rotativos (`RotatingFileHandler`, 1 MB × 3 arquivos).
- [companion/manage.ps1](companion/manage.ps1): `install`, `start`, `stop`, `restart`, `status`, `update`, `logs`, `firewall` e `uninstall` via Agendador de Tarefas Windows (sessão interativa silenciosa `pythonw.exe` no login, reinício automático em falhas, preservação de `config/`).
- Arquitetura Linux equivalente preparada em [companion/linux/](companion/linux/) (`systemd --user` + `manage.sh` — aguardando validação em hardware Linux real).

## [0.5.0] — 2026-12-05 (Baseline Remote Display)
- Servidor HTTP LAN-only somente leitura (`:47321`) + descoberta UDP (`:47322`).
- APK quiosque Android 4.2.2 (API 17, 20,4 KB, ~31,9 MB RAM PSS) com descoberta UDP, recuperação offline antes do boot e controles via Cardputer (`Fn+O/H/P/I/R`).

## [0.4.0] — 2026-12-05 (Macros, System Monitor e BLE GATT)
- Stream Deck 2×3 multi-página (`config/macros.json` com hot-reload), telemetria real (`psutil` + NVIDIA) e serviço BLE GATT NUS 100% sem cabo.

## [0.3.0] — 2026-12-05 (Audio Mixer, Companion e Arquitetura Multiplataforma)
- Protocolo NDJSON v1, mixer por aplicativo (`pycaw`), Now Playing (`SMTC`) e arquitetura de backends Windows/Linux.

## [0.2.0] — 2026-12-05 (Wireless BLE HID)
- BLE HID Consumer Control + Keyboard + Battery Service, seleção explícita `USB`/`BLE` e persistência NVS.

## [0.1.0] — 2026-12-05 (CardDeck Core)
- Firmware base para M5Stack Cardputer, UI retrô CRT double-buffered, USB HID + CDC e backup integral de fábrica (8 MB).
