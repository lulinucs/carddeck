# CardDeck Pocket — Arquitetura, Segurança, Pocket Remote e Guia de Dispositivos

O **CardDeck Pocket** expande o CardDeck para smartphones Android como aplicativo convencional, compartilhando o mesmo backend **CardDeck Companion** e convivendo simultaneamente com o **CardDeck Studio** (Genesis GT-1440) e o **CardDeck Physical** (M5Stack Cardputer).

## 1. Ecossistema Unificado

| Componente | Papel | Tecnologia / Rota |
| --- | --- | --- |
| **CardDeck Companion** | Backend central no PC (telemetria, áudio, SMTC, macros, HTTP `:47321`, UDP `:47322`, Mouse Bridge `:47323`, Pocket Remote `:47324`) | Python 3.12 + APIs nativas Win32 / WinRT (scaffold Linux) |
| **CardDeck Studio** | Painel estacionário para tablet legado (`Genesis GT-1440`, Android 4.2.2) | `/` + `CardDeckDisplay.apk` (`28,4 KB`, `minSdk=17`) |
| **CardDeck Pocket** | Controle remoto portátil para smartphones Android (`minSdk=21`, `targetSdk=34`) | `/pocket` + `CardDeckPocket.apk` (`32,5 KB`, Java puro) |
| **CardDeck Physical** | Periférico físico opcional (`M5Stack Cardputer`, ESP32-S3) | Firmware USB CDC/HID + BLE GATT/HID |

## 2. Decisões Arquiteturais do APK Pocket

- **Base Java compartilhada sem duplicação:** `pocket/android-pocket/build.ps1` compila `ServerDiscovery.java` diretamente de `tablet/android-kiosk/src/com/carddeck/display/ServerDiscovery.java` usando `aapt2`, `javac --release 8`, `d8`, `zipalign` e `apksigner` — **zero Gradle, zero AndroidX/AppCompat, zero bibliotecas externas**.
- **Perfis separados para não comprometer o Genesis:**
  - `CardDeckDisplay.apk` (`com.carddeck.display`, `minSdk=17`, `targetSdk=17`, quiosque/HOME) permanece **100% intocado** para o Android 4.2.2 do Genesis.
  - `CardDeckPocket.apk` (`com.carddeck.pocket`, `minSdk=21`, `targetSdk=34`, assinado v1+v2+v3) é um **aplicativo Android convencional** compatível desde Android 5.0 (incluindo Galaxy M20) até Android 17 (API 37, validado no Motorola Edge 60 Fusion).
- **Garantias não-intrusivas em celulares pessoais:**
  - Não registra `HOME` / launcher, não usa `BOOT_COMPLETED`, não impõe modo quiosque, não altera brilho global, não desinstala apps e não solicita permissões extras (`INTERNET`, `ACCESS_NETWORK_STATE`, `ACCESS_WIFI_STATE` apenas).
  - Trata `WindowInsets` (edge-to-edge do Android 15–17) e `Context.RECEIVER_NOT_EXPORTED` (Android 13–17).
  - Em `onPause()`, suspende o polling HTTP da WebView, libera botões/teclas pressionados (`R`), fecha o TCP do Pocket Remote e pausa o watchdog.

## 3. Segurança Multi-Dispositivo e Pareamento

- **Registro individual (`config/devices.local.json`, gitignored):** cada dispositivo recebe `device_id`, token individual de 192 bits armazenado apenas como hash SHA-256 no disco, cookie `HttpOnly` determinístico por dispositivo, permissões explícitas (`control`, `remote_input`) e preferências independentes (`theme`, `accent`, `sensitivity`, `orientation`, etc.).
- **Retrocompatibilidade:** `config/remote_token.local.json` continua autenticando o Genesis (`studio-legacy`) sem precisar reprovisioná-lo.
- **Pareamento sem cabo (PIN 6 dígitos de uso único, TTL 180s, anti-brute-force):**
  ```powershell
  .\companion\devices.ps1 pair -AllowRemote -Name "Galaxy M20"
  ```
- **Provisionamento direto via USB ADB (sem alterar configurações globais do celular):**
  ```powershell
  # Sempre selecione explicitamente o serial do aparelho alvo:
  .\pocket\provision_pocket.ps1 -Serial <SERIAL> -AllowRemote
  ```
- **Gestão e revogação instantânea (endpoints administrativos restritos exclusivamente a `127.0.0.1`):**
  ```powershell
  .\companion\devices.ps1 list
  .\companion\devices.ps1 allow-remote -DeviceId <id>
  .\companion\devices.ps1 deny-remote -DeviceId <id>
  .\companion\devices.ps1 revoke -DeviceId <id>
  ```
  Revogar um dispositivo invalida na hora tanto o HTTP (`401`) quanto qualquer sessão TCP ativa do Pocket Remote (executando `release_all()` imediatamente).

## 4. Pocket Remote (Touchpad Virtual + Teclado Remoto) e Convivência com Mouse Bridge

- **Canal dedicado:** TCP LAN-only (`:47324`, `TCP_NODELAY=1`), separado do Mouse Bridge (`:47323`), configurável e desativável globalmente em `config/pocket_remote.json` (ou `--disable-pocket-remote`).
- **Injeção nativa Windows (`backends/windows/remote_input.py`):** `user32.SendInput` puro via `ctypes` (sem privilégios de administrador, sem VNC/RDP, sem captura de tela).
  - Touchpad: movimento relativo coalescido, toque simples = clique esq, duplo toque + arraste, trava de arraste, scroll por 2 dedos ou faixa lateral direita para uma mão, clique direito por 2 dedos ou botão físico.
  - Teclado remoto (opt-in): texto Unicode via `KEYEVENTF_UNICODE` (acentuação PT-BR completa) + barra de teclas especiais (`Esc`, `Tab`, `Enter`, `Bksp`, `Del`, setas, `Home`, `End`) e modificadores (`Ctrl`, `Alt`, `Shift`). **Nenhum texto digitado é logado ou armazenado.**
- **Proteções e arbitragem com o Mouse Bridge:**
  - Todos os eventos `SendInput` do Pocket carregam `dwExtraInfo = 0x4344504B`; o hook `WH_MOUSE_LL` do Mouse Bridge ignora explicitamente `LLMHF_INJECTED` e esse marcador (zero loops ou transferências acidentais para o Genesis).
  - Enquanto o mouse físico está capturado para o Genesis (`mouse_bridge.is_captured`), o Pocket Remote bloqueia eventos de mouse (`BUSY`) e chama `release_all()`.
  - Apenas 1 dispositivo Pocket controla o cursor por vez (segundo aparelho recebe `ERR BUSY`); desconexão, pausa do app, timeout de heartbeat (`4,0 s`) ou revogação disparam `release_all()`.

## 5. Medições e Validação Real

### Motorola Edge 60 Fusion (`ZF5258M27T`, Android 17 / API 37, `1220×2712`, WebView `158.0`)
- **APK:** `CardDeckPocket.apk` = **`32,5 KB`** (assinado v1+v2+v3, instalado em `1,18 s`).
- **Bundle Web `/pocket`:** **`88,5 KB`** totais (HTML + CSS + JS, zero dependências externas).
- **Memória do app Android:** **`83,4 MB` PSS** (`85.370 kB`, Chromium 158 64-bit).
- **Companion com HTTP + UDP + Mouse Bridge + Pocket Remote:** **`0,52%` CPU**, **`75,3 MB` RAM**.
- **Launcher padrão verificado após instalação:** `com.motorola.launcher3` (zero alterações no Android pessoal).
- **Testes automatizados (`tests/`):** **24/24 passando** (incluindo pareamento PIN, preferências independentes, revogação, replay-protection, Unicode PT-BR e arbitragem com Mouse Bridge).

### Samsung Galaxy M20 (Preparação)
- O mesmo `CardDeckPocket.apk` (`minSdk=21`, `targetSdk=34`) está pronto para o Galaxy M20 (Android 8.1/9/10) sem alterações específicas de aparelho: basta recarregá-lo, conectar via USB e rodar `.\pocket\provision_pocket.ps1 -Serial <SERIAL_M20> -AllowRemote` (ou instalar o APK e parear via PIN).
- **Status:** preparado arquiteturalmente; **ainda não validado fisicamente no Galaxy M20**.

### Linux (Pop!_OS 24.04)
- Scaffold `backends/linux/remote_input.py` preparado (planejado para Wayland `xdg-desktop-portal` / `libei` e X11 `XTest`); **ainda não validado em hardware Linux**.
