# Changelog — CardDeck

## [0.8.1] — 2026-12-05 (Backend Linux Completo Validado no Pop!_OS 24.04 X11 & Fix de Primeiro Toque no Android 4.2.2)

### Backend Nativo Linux Validado em Hardware Real (Pop!_OS 24.04 LTS / X11 + PipeWire 1.6.8)
- **Áudio PipeWire/PulseAudio (`backends/linux/audio.py`):** controle de volume master, mute, microfone (`@DEFAULT_SOURCE@`) e mixer por aplicativo via `pulsectl` (`libpulse.so.0`, zero subprocessos, imune a locale) com fallback automático em `LC_ALL=C pactl`.
- **Mídia MPRIS2 (`backends/linux/media.py`):** thread dedicada `dbus-next` para `org.mpris.MediaPlayer2.*` (metadata, timeline, seek `SetPosition`, `PlayPause`/`Next`/`Previous`, capas `file://` e `http(s)://` otimizadas em `280×280` JPEG via Pillow), com fallback `playerctl`.
- **Telemetria Linux (`backends/linux/telemetry.py`):** CPU/RAM/Rede/Disco via `psutil`, temperatura real da CPU via `/sys/class/hwmon` (`k10temp`/`coretemp`), GPU NVIDIA direto via `libnvidia-ml.so.1` (zero fork, com fallback `nvidia-smi`/DRM sysfs) e Top 8 processos via leitura direta de `/proc`.
- **Macros Linux (`backends/linux/macros.py`):** `mic_mute` via PipeWire, `lock_screen` (`loginctl`), `screenshot`, `switch_window`, troca de workspace (`Ctrl+Alt+Left/Right`), atalhos X11 XTest, `open_app`, `open_url` (`xdg-open`) e scripts `.sh`/`.py`.
- **Pocket Remote & Mouse Bridge no X11 (`backends/linux/remote_input.py`, `mouse_capture.py`):** injeção nativa `libX11.so.6` + `libXtst.so.6` (mouse relativo, cliques, scroll acumulado, teclas especiais e Unicode PT-BR via keysyms/keycode temporário) e captura `XGrabPointer` + hotkeys globais `XGrabKey` (com máscaras NumLock/CapsLock) + restauração segura de cursor.
- **Serviço permanente e ferramentas Linux (`companion/linux/manage.sh`, `companion/linux/devices.sh`, `tablet/android-kiosk/build.sh`):** instalação `systemd --user` com sincronização de variáveis X11/D-Bus (`~38 MB` RAM), CLI de pareamento/gestão de dispositivos em Bash e build nativo do `CardDeckDisplay.apk` no Linux (sem Gradle).

### Correção de Toque no Genesis GT-1440 (Android 4.2.2 / API 17)
- **Eliminado o "primeiro toque engolido" (`MainActivity.java`):** na API `< 19`, `SYSTEM_UI_FLAG_HIDE_NAVIGATION` interceptava o primeiro toque apenas para reexibir a barra de navegação. Substituído por `SYSTEM_UI_FLAG_LOW_PROFILE | SYSTEM_UI_FLAG_FULLSCREEN` em Android `< 19` (mantendo `IMMERSIVE_STICKY` na API `>= 19`), garantindo resposta imediata já no primeiro toque — compilado no Linux (`28,4 KB`) e validado ao vivo no Genesis GT-1440.
- **Suíte de testes cross-platform (`tests/test_backends.py`, `tests/test_remote_display.py`):** `23/23` testes Linux passando (`1` Windows-only ignorado).

## [0.8.0] — 2026-12-05 (CardDeck Pocket, Multi-Dispositivo Seguro e Pocket Remote)

### Ecossistema Multi-Dispositivo e Segurança Individual
- **Registro individual de dispositivos (`devices.py` / `config/devices.local.json`):** cada smartphone/dispositivo recebe `device_id`, token individual (hash SHA-256 em disco), cookie `HttpOnly` individual, preferências independentes (`theme`, `accent`, `sensitivity`, `orientation`, `immersive`, `keep_screen_on`) e permissões granulares (`control`, `remote_input`), mantendo 100% de retrocompatibilidade com o Genesis GT-1440 (`studio-legacy`).
- **Pareamento seguro e revogação (`companion/devices.ps1`):** pareamento via PIN temporário de 6 dígitos (uso único, TTL 180 s, anti-brute-force) ou provisionamento local USB ADB (`pocket/provision_pocket.ps1`), com administração restrita exclusivamente a `127.0.0.1` e revogação instantânea (invalida HTTP e derruba Pocket Remote na hora).
- **Volume absoluto (`master_vol_set` / `app_vol_set`):** suporte a sliders contínuos coalescidos no Pocket mantendo os comandos relativos do Studio e Cardputer.

### Pocket Remote — Touchpad Virtual e Teclado Remoto (`Smartphone → PC`)
- **Canal TCP LAN-only dedicado (`:47324`, `TCP_NODELAY`):** autenticação individual + exigência explícita de `remote_input=true` + flag global `config/pocket_remote.json` + proteção contra replay por sequência monotônica + rate limit + heartbeat (`4 s`) + `release_all()` automático em desconexão/pausa/revogação.
- **Injeção nativa Windows (`backends/windows/remote_input.py`):** `user32.SendInput` puro via `ctypes` com suporte a movimento relativo, cliques esq/dir, arraste, scroll 2 dedos + faixa lateral, texto Unicode PT-BR (`KEYEVENTF_UNICODE`, zero logging do texto digitado) e barra de teclas especiais/modificadores (`Esc`, `Tab`, `Enter`, `Bksp`, `Del`, setas, `Ctrl`/`Alt`/`Shift`).
- **Arbitragem anti-loop com Mouse Bridge:** eventos `SendInput` marcados com `dwExtraInfo = 0x4344504B` (ignorados pelo hook `WH_MOUSE_LL`), bloqueio mútuo enquanto o mouse físico está capturado para o Genesis (`BUSY`), e lock de controlador único entre múltiplos celulares.

### Aplicativo Android Convencional `CardDeckPocket.apk` (`32,5 KB`) & UI Mobile-First (`/pocket`)
- **APK Java puro compartilhando `ServerDiscovery.java`:** zero dependências externas, `minSdk=21`, `targetSdk=34`, assinado v1+v2+v3, edge-to-edge (`WindowInsets`) e `RECEIVER_NOT_EXPORTED` para Android 13–17 — validado ao vivo no **Motorola Edge 60 Fusion (Android 17 / API 37)** (`83,4 MB` PSS, zero alterações no launcher/sistema pessoal) e preparado para o **Samsung Galaxy M20** (pendente de teste físico).
- **Interface mobile-first (`/pocket`, `88,5 KB`):** navegação inferior ergonômica, suporte retrato + paisagem, Overview rápido, Media Player vertical, Audio Mixer com sliders coalescidos, Macros Stream Deck, System Monitor e aba Remote (Touchpad + Teclado).
- **Testes e desempenho:** **24/24 testes passando** (`tests/test_pocket.py` adicionado), CPU do Companion em **`0,52%`** (`75,3 MB` RAM).

## [0.7.1] — 2026-12-05 (Controle de Brilho Real e Medidor de Bateria do Tablet)

### Energia e Backlight do Tablet (`CardDeckDisplay.apk` `v0.7.1`, `28,4 KB`, `31,9 MB` RAM PSS)
- **Telemetria real de bateria no tablet:** `MainActivity.java` registra `BroadcastReceiver` em `ACTION_BATTERY_CHANGED` expondo percentual (`level`), estado de carregamento (`AC` / `USB` / `BAT`), tensão em `mV` e temperatura (`°C`) para a interface via ponte `@JavascriptInterface` estritamente limitada (`CardDeckDevice`).
- **Controle real do backlight LCD (`5..100%`):** ajustado diretamente via `WindowManager.LayoutParams.screenBrightness`, persistido em `SharedPreferences` (padrão econômico reduzido para `40%`, e brilho ADB padrão em `provision_tablet.ps1` reduzido de `165` para `90`).
- **Economia real no modo Sleep:** o blackout (`Sleep`) agora também reduz fisicamente o backlight LCD para o mínimo do hardware (`1%` / `0.01f`), restaurando automaticamente o brilho configurado ao acordar (`Wake`).
- **Interface de Energia na barra superior:** novo botão/pill ao vivo de bateria + brilho (`#btn-power`, codificado por cor verde/âmbar/vermelho) e modal **Tablet Power & Display** com presets rápidos (`10%`, `25%`, `40%`, `70%`, `100%`), ajuste fino `-10%`/`+10%`, leitura de fonte de energia, tensão e temperatura.

## [0.7.0] — 2026-12-05 (Visual Evolution & Correções Multimídia)

### Correções Multimídia e Relógio (Root Causes Diagnosticados ao Vivo)
- **Capas do Spotify / SMTC corrigidas:** diagnosticado ao vivo que músicas do Spotify chegam via Windows SMTC como PNG `640×640` de ~`648 KB`, ultrapassando o antigo limite de `256 KB` (enquanto podcasts vinham em JPEG menor). Limite elevado para `4 MB`, retry automático na troca de faixa, thread dedicada WinRT MTA (evitando deadlock com `comtypes` STA) e otimização única por faixa via `Pillow` (`648 KB PNG → ~21 KB JPEG 280×280`, **30× menor** para o Android 4.2.2) com fallback visual SVG elegante.
- **Barra de progresso real + click-to-seek:** corrigido cálculo da timeline SMTC somando o tempo decorrido desde `last_updated_time * playback_rate` quando `PLAY` (congelando em `PAUSE`), expondo `timeline_valid` e `can_seek`, interpolação local suave a cada `1 s` no cliente e suporte a **seek por clique** (`POST /api/cmd` `media_seek`) quando a sessão multimídia suporta `is_playback_position_enabled`.
- **Relógio sincronizado pelo companion:** eliminada a diferença de +1 hora causada pela base de fusos de 2013 do Android 4.2.2 (horário de verão brasileiro obsoleto), utilizando o horário e offset UTC reais do computador (`clock.epoch_ms` + `clock.utc_offset_min`) com atualização local contínua.

### Redesign Visual Completo — CardDeck Studio (100% WebKit 534 / Android 4.2.2)
- Identidade visual própria de instrumento dedicado em **Bento Grid assimétrico (`1280 × 800`)**, tipografia `Roboto`/`Droid Sans` + monospace tabular, zero frameworks, zero fontes remotas, zero alterações necessárias no APK (`24,4 KB`).
- **Overview com controle imediato:** Hero de Mídia (capa `162×162`, progresso ao vivo, `Prev`/`Play-Pause`/`Next`/`Mute`), Quick Audio Mixer (Master `-5`/`+5` + top apps), System Vitals 2×2 e Quick Macros 2×3 clicáveis + header unificado com relógio/data, status `LIVE`, `MOUSE` e `CP`.
- **4 telas expandidas refinadas:** Studio Media Player (capa `292×292`, barra seekable e dock), Pro Audio Console (canais com ícones monograma e ordem estável), Macros Control Surface (ícones SVG inline + abas de páginas + confirmação modal) e System Monitor (medidores limpos + Top 8 processos).
- **Temas e cor de destaque:** `Dark` (Obsidian Studio), `Light` (Matte Paper diurno) e `Retro` (CRT clássico preservado) + 4 cores de destaque persistentes (`Amber`, `Mint`, `Red`, `Blue`).
- **Desempenho mantido:** CPU do companion em **`0,70%`**, bundle web total de **`90,3 KB`** carregado em **`11,1 ms`**, **21/21 testes unitários passando**.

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
