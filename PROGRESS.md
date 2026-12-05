# CardDeck — Progresso, Decisões Técnicas e Matriz de Validação

## Estado Atual — Ecossistema Multi-Dispositivo, CardDeck Pocket & Linux Validado (`v0.8.1`)

- **Backend Linux completo validado em hardware real (`v0.8.1`, Pop!_OS 24.04 LTS / X11 + PipeWire 1.6.8 + GTX 1650 + Genesis GT-1440):**
  - Áudio PipeWire/PulseAudio (`pulsectl` direto em `libpulse.so.0` + fallback `LC_ALL=C pactl`), mídia MPRIS2 D-Bus (`dbus-next` + Pillow JPEG + fallback `playerctl`), telemetria nativa (`psutil` + temperatura real da CPU via `hwmon`/`k10temp` + `libnvidia-ml.so.1` sem fork + Top 8 processos via `/proc`) e macros Linux (`loginctl`, `xdg-open`, XTest).
  - **Pocket Remote (`backends/linux/remote_input.py`)** e **Mouse Bridge (`backends/linux/mouse_capture.py`)** implementados em `ctypes` puro sobre `libX11.so.6` + `libXtst.so.6` (`XGrabPointer`/`XGrabKey`, Unicode PT-BR, `release_all()`/`atexit`).
  - Serviço permanente `systemd --user` instalado via [companion/linux/manage.sh](companion/linux/manage.sh) (`~38,1 MB` RAM), CLI de pareamento [companion/linux/devices.sh](companion/linux/devices.sh) e compilação nativa do APK no Linux via [tablet/android-kiosk/build.sh](tablet/android-kiosk/build.sh).
  - **Correção do primeiro toque no Android 4.2.2 (`MainActivity.java`):** substituição de `SYSTEM_UI_FLAG_HIDE_NAVIGATION` por `SYSTEM_UI_FLAG_LOW_PROFILE` em API `< 19`, eliminando o comportamento do Android 4.2.2 de engolir o primeiro toque para acordar a barra inferior; recompilado no Linux (`28,4 KB`) e validado ao vivo no Genesis GT-1440 (HTTP + macros + Mouse Bridge `connected: True`).
- **Versões baseline preservadas:** tags Git `v0.5.0`, `v0.6.0`, `v0.6.1`, `v0.7.0`, `v0.7.1` e `v0.8.0`.
- **CardDeck Pocket & Multi-Dispositivo (`v0.8.0`, validado ao vivo no Motorola Edge 60 Fusion — Android 17 / API 37):**
  - Registro multi-dispositivo individual (`devices.py`, `config/devices.local.json`, `companion/devices.ps1`) com PIN de 6 dígitos / provisionamento USB ADB, preferências independentes por dispositivo, permissão explícita `remote_input` e revogação instantânea — 100% retrocompatível com o Genesis GT-1440 (`studio-legacy`).
  - **Pocket Remote (`Smartphone → PC`):** canal TCP LAN-only `:47324`, Win32 `SendInput` (`backends/windows/remote_input.py`) para touchpad relativo, cliques, arraste, scroll, texto Unicode PT-BR e teclas especiais, arbitragem anti-loop com o Mouse Bridge (`0x4344504B` + bloqueio `BUSY`), e `release_all()` automático em desconexão/pausa/revogação.
  - **APK convencional `CardDeckPocket.apk` (`32,5 KB`, `minSdk=21`, `targetSdk=34`, Java puro, reutilizando `ServerDiscovery.java`):** instalado e conectado via Wi-Fi LAN no **Motorola Edge 60 Fusion (Android 17 / API 37)** consumindo **`83,4 MB` PSS**, sem alterar launcher (`com.motorola.launcher3` preservado) nem configurações globais; bundle web `/pocket` de **`88,5 KB`**; Companion em **`0,52%` CPU** e **`75,3 MB` RAM**; **24/24 testes unitários e de integração passando**.
  - **Validação ao vivo do Pocket Remote no Motorola Edge 60 Fusion:** touchpad relativo, cliques e scroll validados sobre TCP `:47324` (`290` movimentos, `1` clique e `94` scrolls com `0` pacotes descartados e desconexão limpa).
  - **Samsung Galaxy M20:** APK compatível (`minSdk=21`) e fluxo de provisionamento prontos; **não validado fisicamente** (falha de carga/USB no aparelho de testes).
- **Controle de brilho real e medidor de bateria do tablet (`v0.7.1`, validado ao vivo no GT-1440):**
  - APK quiosque `v0.7.1` (`28,4 KB`, **`31,9 MB` RAM PSS**) com `ACTION_BATTERY_CHANGED` (`level`, `AC`/`USB`/`BAT`, `mV`, `°C`), controle físico do backlight via `WindowManager.LayoutParams.screenBrightness` (`5..100%`, persistido em `SharedPreferences`, padrão `40%`) e redução física do backlight para `1%` (`0.01f`) durante `Sleep`.
  - Novo pill de bateria/brilho no header (`#btn-power`) e modal **Tablet Power & Display** (`10%`/`25%`/`40%`/`70%`/`100%`, `-10%`/`+10%`, fonte, mV, °C).
  - Provisionamento ADB (`tablet/provision_tablet.ps1`) reduzido para brilho inicial `90/255` (~35%) para melhorar balanço energético em carga contínua.
- **Correções multimídia e relógio validadas ao vivo:**
  - **Capas Spotify/SMTC:** limite aumentado `256 KB → 4 MB`, retry na troca de faixa, loop WinRT em thread MTA dedicada e transcodificação única via `Pillow` (`648 KB PNG → ~21,4 KB JPEG 280×280`, 30× menor) + fallback SVG elegante.
  - **Timeline real + seek:** cálculo `position + (now_utc - last_updated_time) * rate` em `PLAY`, congelamento em `PAUSE`, interpolação suave local (`1 s`) e click-to-seek (`media_seek`) quando `is_playback_position_enabled = True`.
  - **Relógio do companion:** sincronizado via `clock.epoch_ms` + `clock.utc_offset_min` do PC (imune ao tzdata 2013 / horário de verão antigo do Android 4.2.2).
- **Redesign CardDeck Studio (`v0.7.0`, zero alterações no APK `24,4 KB`):**
  - Bento Grid assimétrico com controle imediato no Overview + 4 visões expandidas refinadas (`Media`, `Mixer`, `Macros`, `System`) + temas `Dark` / `Light` / `Retro` + 4 cores de destaque (`Amber`, `Mint`, `Red`, `Blue`).
  - Desempenho medido: CPU do companion **`0,70%`**, bundle web **`90,3 KB`** em **`11,1 ms`**, **21/21 testes unitários OK**.
- **Mouse Bridge Nativo — Etapa 1 (Atalho Manual, opcional, desativado por padrão em `config/mouse_bridge.json`):**
  - Captura Windows (`WH_MOUSE_LL` somente quando ativo + `RegisterHotKey` `Ctrl+Alt+G` / emergência `Ctrl+Alt+Esc` + liberação em suspensão/queda/timeout) e scaffold Linux preparados.
  - Canal TCP autenticado LAN-only (`:47323`, `TCP_NODELAY`, `30 Hz` coalescido, cliques ordenados, heartbeat `1 s` / timeout `2,5 s`).
  - APK `v0.6.1` (`24,4 KB`, **`31,4 MB` RAM PSS**) com `CursorOverlayView` (sem `SYSTEM_ALERT_WINDOW`, dirty-rect sem redesenhar WebView) e cliques locais via `webView.dispatchTouchEvent`, instalado e conectado ao vivo na LAN no Genesis GT-1440.
  - **Etapa 2 (travessia automática de borda)** deliberadamente aguardando validação física da Etapa 1 com o usuário.
- **Mudança de paradigma concluída:** `PC ↔ Companion ↔ Tablet Genesis` opera como plataforma principal independente; o M5Stack Cardputer (`v0.6.0` compilado sem Hermes e com `Fn+L`) segue suportado como periférico opcional.
- **Auditoria de desempenho e otimizações validadas:**
  - CPU do companion caiu de **`21,93%`** (`87,7%` de 1 núcleo) para **`0,90%`** (`3,6%` de 1 núcleo) — **24,4× menos CPU**.
  - Coleta de processos caiu de **`1.973,2 ms`** para **`11,1 ms`** (`NtQuerySystemInformation`).
  - Coleta de GPU caiu de **`112,6 ms`** para **`2,4 ms`** (`nvml.dll` direto, com fallback `nvidia-smi`).
  - Comandos de volume via `POST /api/cmd` executam em **`17,8 ms`** no servidor (thread de telemetria e mídia 100% desacopladas).
- **Remote Display interativo touch-first (`1280 × 800`, Android 4.2.2):**
  - Overview 2×2 sem Hermes (`Media Deck`, `System Monitor`, `Audio Mixer`, `Macros`), 4 visões detalhadas em tela cheia com botão grande `< OVERVIEW`, temas `DARK` (CRT) e `LIGHT` (LCD diurno) persistentes, blackout dispensável por toque e autenticação local via USB ADB (`HttpOnly` cookie + anti-CSRF + rate limit).
  - APK quiosque próprio (`20,4 KB`, `minSdk=17`, zero deps) instalado e rodando no Genesis GT-1440 consumindo **`30,9 MB` RAM PSS**.
- **Instalação permanente Windows + arquitetura Linux:**
  - Serviço permanente instalado no Agendador de Tarefas (`CardDeckCompanion`, `pythonw.exe` silencioso no login, auto-restart em falhas, instância única e logs rotativos em `%LOCALAPPDATA%\CardDeck\logs\companion.log`) via [companion/manage.ps1](companion/manage.ps1).
  - Unidade `systemd --user` e [companion/linux/manage.sh](companion/linux/manage.sh) preparados para Pop!_OS 24.04 (não validados em hardware Linux).

## Matriz de Validação (Testes Automatizados vs. Hardware Real vs. Pendentes)

### Testes Automatizados (24/24 passando — `unittest`)
- [x] Protocolo NDJSON v1 (`test_protocol.py` — 5/5 OK).
- [x] Arquitetura de backends Windows/Linux e rejeição de macros não autorizadas (`test_backends.py` — 4/4 OK).
- [x] API HTTP autenticada, anti-CSRF (`403`), cross-origin (`403`), não autenticado (`401`), cookie `HttpOnly`, ausência de Hermes, persistência de tema, confirmação obrigatória de macros disruptivas, controles OS sem Cardputer, otimização JPEG de capas e trava de instância única (`test_remote_display.py` — 8/8 OK).
- [x] Mouse Bridge Etapa 1: desativado por padrão, rejeição de token inválido, toggle seguro sem tablet, coalescência de movimentos (`30 Hz`), cliques ordenados, liberação de emergência, perda de foco (`R`) e timeout de heartbeat (`test_mouse_bridge.py` — 4/4 OK).
- [x] CardDeck Pocket & Multi-Dispositivo: rotas `/pocket` + coexistência com Studio, pareamento PIN uso único, preferências independentes, revogação instantânea HTTP + TCP, proteção contra replay, texto Unicode PT-BR, permissões `remote_input` e arbitragem anti-conflito com Mouse Bridge (`test_pocket.py` — 3/3 OK).

### Testes Validados no Hardware Real (PC Windows + Genesis GT-1440 + Cardputer)
- [x] **Mouse Bridge (Etapa 1) ao vivo no GT-1440:** `CardDeckDisplay.apk` `v0.6.1` (`24,4 KB`, **`31,4 MB` RAM PSS**), conexão TCP autenticada `:47323` na LAN (**RTT `16,0 ms`**, `487` movimentos e `92` cliques validados em uso real), atalhos registrados sem conflito (`Ctrl+Alt+G` / `Ctrl+Alt+Esc`) e CPU do companion inalterada (**`0,88%`**). Etapa 2 (travessia automática de borda) planejada.
- [x] **Cenários 1, 2 e 3 (Independência):** companion iniciado com `--no-cardputer --no-ble`, servindo volume, mídia e estado ao vivo sem Bluetooth e sem Cardputer.
- [x] **Cenários 4 e 6 (Volume & Audio Mixer no tablet):** toques reais no GT-1440 ajustaram volume e mute do Firefox (`100% → 95% → MUTE → UNMUTE`) com autenticação `HttpOnly` e feedback instantâneo; latência E2E medida de `17,8 ms`.
- [x] **Cenários 5, 7 e 8 (Mídia, Macros e System Monitor sem Cardputer):** endpoints SMTC (`play_pause`/`next`/`prev`), macros diretas no SO e telemetria desacoplada validados.
- [x] **Cenários 9, 10, 11 e 12 (Cardputer conectado/desconectado e sincronização):** serviço permanente conectou automaticamente ao Cardputer via BLE GATT em paralelo ao tablet e sincronizou alterações de estado.
- [x] **Cenários 14 e 15 (Queda/retorno do companion e mudança de IP):** validados ao vivo no GT-1440 (overlay `STALE`/nativo + redescoberta automática UDP `47322` após troca de IP DHCP na LAN).
- [x] **Instância única e serviço permanente Windows:** `CardDeckCompanion` rodando silenciosamente em `pythonw.exe` via Agendador de Tarefas; segunda instância encerrada automaticamente com código `0`.
- [x] **Compilação limpa do firmware `v0.6.0` (sem Hermes + `Fn+L`):** `RAM: 22,2%`, `Flash: 36,8%` (pronto para gravar quando o Cardputer for plugado via USB).

### Pendentes de Validação em Uso Real pelo Usuário
- [ ] **Cenário 13 (Falha Bluetooth em execução prolongada):** validar desligando o rádio Bluetooth do PC durante uso contínuo do tablet.
- [ ] **Cenário 16 (Reinicialização completa do tablet e do PC + login + suspensão):** validar boot completo do PC (Agendador de Tarefas no login), retorno de suspensão e boot do GT-1440 com `CardDeck Display` selecionado como *Home Launcher* (`Sempre`).
- [ ] **Cenário 17 e 18 (Persistência do tema após reboot completo e uso prolongado por horas).**
- [ ] **Gravação do firmware `v0.6.0` no Cardputer** (quando conectar o cabo USB, rodar `pio run -t upload --upload-port COM5` para remover a aba Hermes também no Cardputer e habilitar `Fn+L`).
- [ ] **Validação interativa no Motorola Edge 60 Fusion (tela desbloqueada):** testar uso real do touchpad virtual, cliques, scroll, teclado remoto PT-BR, orientação horizontal e operação simultânea com o Genesis GT-1440 + Mouse Bridge.
- [ ] **Validação física no Samsung Galaxy M20:** após recarregar a bateria, instalar `CardDeckPocket.apk` via `.\pocket\provision_pocket.ps1 -Serial <SERIAL> -AllowRemote` e validar compatibilidade real.
- [x] **Validação real em Linux (Pop!_OS 24.04 / X11 + PipeWire):** `backends/linux/` completo, `systemd --user` (`38,1 MB` RAM), telemetria real (CPU `k10temp`, GTX 1650 NVML, `/proc`), áudio PipeWire, macros (`ALT+TAB`), Pocket Remote XTest (`backend_available: True`), Mouse Bridge X11 conectado ao Genesis GT-1440, build nativo de APK (`build.sh`) e correção de primeiro toque `LOW_PROFILE` validados fisicamente (`23/23` testes Linux passando).
- [ ] **Suporte nativo Wayland puro (`xdg-desktop-portal` / `libei`):** entrada remota e captura de mouse para sessões sem X11.

## Próximos Passos

1. Validação contínua em uso diário no Linux (Pop!_OS 24.04) e Windows (incluindo reinicialização/suspensão e pareamento do CardDeck Pocket no Linux).
2. **Próxima Sprint — Fase 5 (Hermes):** integração real do painel de agentes, cotas e notificações.
3. **Wayland nativo (`xdg-desktop-portal` / `libei`)** e **Mouse Bridge Etapa 2 (borda de monitor)**.
