<p align="center">
  <img src="docs/assets/banner.svg" alt="CardDeck — Obsolescência não é inutilidade" width="100%">
</p>

<h1 align="center">CardDeck</h1>

<p align="center">
  <strong>Obsolescência não é inutilidade.</strong><br>
  Plataforma local-first de controle e monitoramento do computador que reaproveita tablets antigos, smartphones e microcontroladores em um único ecossistema leve.
</p>

<p align="center">
  <img src="https://img.shields.io/badge/vers%C3%A3o-v0.8.0--exp-F59E0B?style=flat-square" alt="Versão v0.8.0-exp">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Android-Java%20Puro%20(API%2017%2B%20%7C%2021%2B)-34D399?style=flat-square&logo=android&logoColor=white" alt="Android Java Puro">
  <img src="https://img.shields.io/badge/ESP32--S3-Cardputer-F43F5E?style=flat-square&logo=espressif&logoColor=white" alt="ESP32-S3">
  <img src="https://img.shields.io/badge/Windows-Validado-60A5FA?style=flat-square" alt="Windows Validado">
  <img src="https://img.shields.io/badge/Linux-Validado%20(Pop!__OS%20X11)-34D399?style=flat-square" alt="Linux Validado (Pop!_OS X11)">
  <img src="https://img.shields.io/badge/licen%C3%A7a-Lata%20v0.3.1-F59E0B?style=flat-square" alt="Licença Lata v0.3.1">
</p>

<p align="center">
  <a href="#o-que-é-o-carddeck">O que é</a> •
  <a href="#como-tudo-começou">História</a> •
  <a href="#conheça-o-ecossistema">Ecossistema</a> •
  <a href="#arquitetura">Arquitetura</a> •
  <a href="#engenharia-do-apk-android">APK de 28 KB</a> •
  <a href="#mouse-bridge">Mouse Bridge</a> •
  <a href="#instalação-e-primeiros-passos">Instalação</a> •
  <a href="#segurança-e-privacidade">Segurança</a>
</p>

<p align="center">
  <img src="docs/assets/screenshots/studio-overview-light.png" alt="CardDeck Studio rodando ao vivo em um Genesis GT-1440 (Android 4.2.2, 1280×800)" width="92%">
  <br>
  <sub>Captura real tirada via ADB do <strong>CardDeck Studio</strong> rodando em um <strong>Genesis GT-1440 (2013, Android 4.2.2, 758 MB de RAM)</strong>: capa real do Spotify, timeline ao vivo, mixer de áudio, telemetria do PC, macros, indicador do Mouse Bridge e medidor real de bateria/brilho.</sub>
</p>

---

## O que é o CardDeck?

O **CardDeck** é uma plataforma pessoal, local e multidispositivo para controlar e monitorar o computador usando equipamentos que você provavelmente já tem parados em uma gaveta: um tablet Android de dez anos atrás, um smartphone ou um pequeno ESP32 de mesa.

Todos os dispositivos conversam diretamente com um único serviço leve rodando no computador (**CardDeck Companion**) pela rede local, USB ou Bluetooth LE — **sem nuvem, sem conta, sem assinatura e sem transmitir vídeo da tela**.

Ele não tenta competir comercialmente com Stream Deck, Touch Portal ou spacedesk. É um projeto experimental, funcional e de uso diário construído sobre alguns princípios simples:

- **Obsolescência não é inutilidade:** um hardware antigo ainda pode ser excelente quando o software respeita seus limites.
- **Reaproveitar antes de comprar:** olhar para o que já existe na mesa antes de abrir outra aba de compras.
- **Simplicidade como decisão arquitetural:** tecnologias nativas, poucas dependências e protocolos fáceis de inspecionar.
- **Funcionamento local e privacidade:** tudo roda na sua rede doméstica, sob o seu controle.

---

## Como tudo começou

O CardDeck começou pequeno: a vontade de montar um controlador multimídia físico para a mesa com um ESP32, alguns botões e potenciômetros.

Antes mesmo de sair comprando peças, olhei para a mesa e percebi que já tinha um **M5Stack Cardputer** parado, com tela, teclado físico, bateria e ESP32-S3 prontos para uso. Em vez de montar outro hardware do zero, escrevi um firmware próprio para ele — primeiro como teclado multimídia USB/BLE HID, depois com um serviço Companion em Python para mixer por aplicativo, capa/nome da música, macros e telemetria do PC.

Logo depois apareceu outra vítima de gaveta: um antigo tablet **Genesis GT-1440**, de meados de 2013, com **Android 4.2.2 (API 17)** e **menos de 1 GB de RAM**. Para aplicativos modernos, era praticamente peso de papel: navegador travado, certificados vencidos, touchscreen péssimo e uma bateria LiFe cansada. Em vez de descartá-lo, surgiu a pergunta óbvia: *e se ele virasse um painel fixo de mesa?*

A partir daí, cada limitação real do hardware puxou a etapa seguinte do projeto:

1. **WebKit de 2013 e pouca RAM** → nasceu um aplicativo Android nativo em Java puro, compilado direto com as ferramentas do SDK (sem Gradle nem bibliotecas externas), pesando **20,4 KB** na primeira versão e rodando uma interface ES5 limpa em `1280×800`.
2. **Touchscreen horrível no Genesis** → motivou o **Mouse Bridge**: em vez de insistir em tocar na tela imprecisa ou instalar um monitor virtual pesado que envia vídeo comprimido, o mouse físico do PC passa a controlar um cursor desenhado nativamente no Android e despacha cliques direto na WebView.
3. **Bateria drenando na porta USB** → motivou leitura real de bateria (`ACTION_BATTERY_CHANGED`), controle físico do backlight LCD direto na janela do aplicativo e redução física do brilho para `1%` no modo `Sleep`.
4. **Vontade de controlar o PC longe da mesa** → abriu caminho para o **CardDeck Pocket**, levando o mesmo backend e identidade visual para smartphones Android como aplicativo convencional, acrescentando o inverso do Mouse Bridge: um **touchpad virtual e teclado remoto** (`Pocket Remote`) direto para o PC.

No fim, um experimento de controle de volume virou uma pequena plataforma multidispositivo — moldada pelas restrições reais de cada equipamento que foi entrando na brincadeira.

---

## Conheça o ecossistema

Todos os nomes abaixo são **modalidades do mesmo projeto**, compartilhando o mesmo servidor, o mesmo cache de telemetria e o mesmo estado em tempo real.

| Componente | O que é e para que serve | Tecnologias | Hardware validado | Estado atual |
| --- | --- | --- | --- | --- |
| **CardDeck Companion** | Serviço central executado na sessão do usuário no PC. Coleta áudio, mídia, telemetria e macros uma única vez e serve todos os clientes conectados. | Python 3.12, Windows (`pycaw`, WinRT SMTC, `NtQuerySystemInformation`, `nvml.dll`) · Linux (`pulsectl`/PipeWire, `dbus-next`/MPRIS2, `hwmon`, `libnvidia-ml.so.1`, X11 XTest/`XGrabPointer`), `Pillow`, `psutil`, `bleak`, `pyserial`, HTTP/UDP/TCP nativos | PC Windows 10/11 (`pythonw.exe`) · PC Pop!_OS 24.04 X11 (`systemd --user`, `~38 MB` RAM) | **Validado no Windows e Linux (X11)** · Wayland input portal planejado |
| **CardDeck Studio** | Painel estacionário de mesa (`1280×800`) para tablets antigos dedicados, com Bento Grid, Mouse Bridge e gestão de energia/backlight. | Web UI ES5 (`/`), APK quiosque Java puro (`com.carddeck.display`, `28,4 KB`, `minSdk=17`) | **Genesis GT-1440** (Android 4.2.2, API 17, 758 MB RAM) | **Implementado e validado** |
| **CardDeck Pocket** | Aplicativo Android convencional para smartphones: controle remoto portátil mobile-first + touchpad virtual e teclado remoto para o PC. | Web UI mobile-first (`/pocket`), APK convencional Java puro (`com.carddeck.pocket`, `32,5 KB`, `minSdk=21`, `targetSdk=34`) | **Motorola Edge 60 Fusion** (Android 17 / API 37) | **Validado no Motorola** · Galaxy M20 preparado (não validado fisicamente) |
| **CardDeck Physical** | Controlador físico opcional e independente de mesa usando teclado/tela do Cardputer via USB ou BLE. | C++ / Arduino / PlatformIO (`M5Cardputer`, `M5Unified`, `M5GFX`, `ArduinoJson`), USB HID/CDC + BLE HID/GATT | **M5Stack Cardputer** (ESP32-S3, 8 MB Flash) | **Validado** (firmware `v0.6.0` compilado; v0.5.0+ validado via USB e BLE) |

---

## Funcionalidades

### CardDeck Companion (Backend central)
- **Coleta única compartilhada:** telemetria em thread separada com cadências escalonadas (CPU/RAM/Rede `2 s`, GPU `nvml.dll` `3 s`, Top 8 processos via `NtQuerySystemInformation` `4 s`, Disco `15 s`) e mídia WinRT SMTC em thread MTA dedicada — comandos HTTP nunca travam esperando telemetria.
- **Capas de álbuns otimizadas:** lê capas do SMTC (incluindo PNGs `640×640` de ~`650 KB` do Spotify), redimensiona e converte uma única vez por faixa via `Pillow` para JPEG `280×280` (~`21 KB`, 30× menor para hardware legado) com fallback SVG.
- **Timeline real + seek:** calcula o avanço real da faixa (`position + elapsed × rate`), interpola localmente a cada segundo e suporta *seek* por clique/toque quando o player expõe `is_playback_position_enabled`.
- **Relógio autoritativo:** sincroniza data/hora e fuso UTC reais do PC, eliminando o erro de +1 h causado pela base de fusos de 2013 (horário de verão antigo) no Android 4.2.2.
- **Multidispositivo e segurança local:** registro individual de aparelhos (`config/devices.local.json`), pareamento por PIN de 6 dígitos (uso único), permissões separadas (`control` e `remote_input`), preferências independentes por dispositivo e revogação instantânea — preservando retrocompatibilidade total com o Genesis.
- **Execução permanente (Windows):** serviço silencioso em `pythonw.exe` via Agendador de Tarefas, reinicialização automática em falhas, trava de instância única e logs rotativos.

### CardDeck Studio (Tablet dedicado — `/`)
- **Overview Bento Grid (`1280×800`):** Media Hero com capa e controles inline, Quick Audio Mixer, System Vitals 2×2 e Quick Macros 2×3.
- **4 telas expandidas:** Media Player (capa grande + barra seekable), Pro Audio Console (Master + apps paginados com ordem estável e favoritos), Macros Surface (páginas + confirmação modal para ações sensíveis) e System Monitor (Top 8 processos, rede e uptime).
- **Temas e cores de destaque:** `Dark` (Obsidian), `Light` (Matte Paper) e `Retro` (CRT clássico) + 4 cores de destaque (`Amber`, `Mint`, `Red`, `Blue`).
- **Descoberta automática e recuperação:** UDP broadcast (`47322`), persistência do último servidor, redescoberta automática após troca de IP por DHCP e overlay nativo quando o PC está desligado.
- **Mouse Bridge nativo (Etapa 1):** controla o painel do tablet usando o mouse físico do PC via atalho `Ctrl + Alt + G` (emergência `Ctrl + Alt + Esc`).
- **Gerenciamento energético real:** leitura de bateria/tensão/fonte/temperatura (`ACTION_BATTERY_CHANGED`), controle físico do backlight (`5%–100%`) na janela do app e redução física do backlight para `1%` ao ativar `Sleep` (1 toque/clique acorda).

### CardDeck Pocket (Smartphones Android — `/pocket`)
- **Aplicativo Android convencional:** abre e fecha normalmente, sem alterar launcher, boot ou configurações globais do celular; suspende polling e desconecta TCP ao ir para segundo plano.
- **Experiência mobile-first:** navegação inferior ao alcance do polegar, suporte vertical e horizontal (suporte de mesa), **Overview**, **Media** vertical seekable, **Mixer** com sliders contínuos coalescidos + botões `-5`/`+5`/`Mute`, **Macros** em grade portátil e **System** usando o mesmo cache do Companion.
- **Pocket Remote (Touchpad Virtual + Teclado Remoto):** controla o mouse e o teclado do PC diretamente do celular via TCP LAN-only (`:47324`) e Win32 `SendInput` — movimento relativo, sensibilidade ajustável, toque para clique esquerdo, duplo toque + arraste, trava de arraste, scroll por 2 dedos ou faixa lateral para uma mão, clique direito, teclado Unicode (acentuação PT-BR, **sem logar o texto digitado**) e barra de teclas especiais (`Esc`, `Tab`, `Enter`, `Bksp`, `Del`, setas, `Ctrl`, `Alt`, `Shift`).
- **Ajustes opcionais da janela:** modo imersivo, manter tela ligada em uso, travar orientação (Auto/Vertical/Horizontal) e brilho apenas da janela do aplicativo.

### CardDeck Physical (M5Stack Cardputer — periférico opcional)
- **Operação independente de SO:** comandos multimídia básicos via USB HID / BLE HID (HOGP) e sincronização avançada (mixer, now playing, macros, telemetria, controle de tema/blackout do Studio) via USB CDC ou BLE GATT.

---

## Galeria

| CardDeck Studio — Overview (`Light`, Genesis GT-1440 real) | Identidade do Ecossistema |
| --- | --- |
| ![CardDeck Studio Overview Light no Genesis GT-1440](docs/assets/screenshots/studio-overview-light.png) | ![CardDeck Social Preview](docs/assets/social-preview.svg) |

> **Nota transparente sobre a galeria:** a captura acima foi extraída diretamente via ADB do Genesis GT-1440 rodando a versão `v0.7.1` do APK Studio. Capturas adicionais do tema `Dark`, telas expandidas, capturas do **CardDeck Pocket** no smartphone e fotografias físicas da mesa (Genesis + Cardputer + celular) serão adicionadas assim que fotografadas.

---

## Arquitetura

Todos os clientes compartilham o mesmo estado mantido pelo Companion, sem duplicar consultas ao sistema operacional. Uma alteração feita no celular (ex.: pausar música ou mudar o volume) é refletida automaticamente no Genesis e no Cardputer.

```mermaid
flowchart LR
    subgraph PC["Computador (Windows & Linux X11 validados)"]
        OS["SO Nativo<br/>Windows: pycaw · SMTC · NVML · SendInput<br/>Linux: PipeWire · MPRIS2 · hwmon · NVML · X11"]
        COMP["CardDeck Companion (Python)<br/>Cache compartilhado · DeviceRegistry · Allowlist"]
        OS <--> COMP
    end

    subgraph LAN["Rede Local (LAN-Only · Zero Nuvem)"]
        HTTP["HTTP :47321<br/>Estado · Telemetria · Comandos · Capas"]
        UDP["UDP :47322<br/>Descoberta automática"]
        MB["TCP :47323<br/>Mouse Bridge (PC → Tablet)"]
        PR["TCP :47324<br/>Pocket Remote (Celular → PC)"]
    end

    subgraph DEVICES["Dispositivos"]
        STUDIO["CardDeck Studio<br/>Genesis GT-1440 (Android 4.2.2)<br/>APK 28,4 KB · WebView + Cursor Canvas"]
        POCKET["CardDeck Pocket<br/>Smartphones Android (API 21–37)<br/>APK 32,5 KB · Touchpad & Teclado"]
        PHYS["CardDeck Physical (opcional)<br/>M5Stack Cardputer (ESP32-S3)<br/>USB HID/CDC ou BLE HID/GATT"]
    end

    COMP <--> HTTP
    COMP <--> UDP
    COMP --> MB
    PR --> COMP

    HTTP <--> STUDIO
    UDP <--> STUDIO
    MB --> STUDIO

    HTTP <--> POCKET
    UDP <--> POCKET
    POCKET --> PR

    COMP <-->|"USB CDC / BLE GATT"| PHYS
```

Documentação detalhada em [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) e [docs/PROTOCOL.md](docs/PROTOCOL.md).

---

## Decisões de engenharia

A ausência de frameworks pesados aqui **não** é uma tese universal contra ferramentas modernas — é uma decisão pragmática moldada pelos equipamentos reais do projeto:

- **Python no Companion:** iterar rápido em cima das APIs nativas do Windows (`pycaw`, `winrt`, `ctypes` para `NtQuerySystemInformation`, `nvml.dll`, `WH_MOUSE_LL` e `SendInput`) mantendo o serviço legível, portável e consumindo **`~0,52%` de CPU** e **`~75 MB` de RAM** após desacoplar as threads de coleta.
- **Java puro + WebView no Android:** bibliotecas como AndroidX/Compose/Flutter descartaram o Android 4.2.2 há muito tempo e adicionam dezenas de megabytes a um aparelho com 758 MB de RAM. Usar apenas o `android.jar` nativo manteve o APK Studio em **`28,4 KB`** e o Pocket em **`32,5 KB`**, compartilhando o mesmo `ServerDiscovery.java`.
- **Separação entre interface web e camada nativa:** tudo o que é layout, temas, mixer, macros e telemetria vive no HTML/CSS/JS servido pelo Companion (atualiza instantaneamente sem recompilar APK). Tudo o que depende de hardware ou baixa latência (descoberta UDP, brilho do backlight, bateria, cursor em `Canvas`, TCP do Mouse Bridge e TCP do Pocket Remote) vive no Java nativo, exposto por pontes `@JavascriptInterface` estritamente limitadas.
- **Isolamento entre Studio (ES5) e Pocket (moderno):** `/` preserva 100% de compatibilidade com o WebKit 534 do Android 4.2.2 (zero Flexbox, zero CSS Grid, zero CSS variables, ES5 puro), enquanto `/pocket` vive isolado para aproveitar recursos de WebViews modernos (Android 5–17) sem nunca quebrar o tablet antigo.
- **Sessões `HttpOnly` determinísticas e recuperação automática:** os cookies de sessão são derivados via HMAC do segredo local por dispositivo (e invalidados na hora em caso de revogação), garantindo que o tablet permaneça autenticado após reinicializações do PC ou trocas de IP DHCP, sem expor tokens no HTML/JS.

---

## Engenharia do APK Android

Os dois APKs são compilados diretamente com as ferramentas de linha de comando do Android SDK e JDK 17 — **sem Gradle, sem Android Studio, sem Kotlin, sem AndroidX e sem bibliotecas de terceiros**.

Cadeia exata executada por [tablet/android-kiosk/build.ps1](tablet/android-kiosk/build.ps1) e [pocket/android-pocket/build.ps1](pocket/android-pocket/build.ps1):

```text
aapt2 compile ──▶ aapt2 link ──▶ javac (--release 8) ──▶ d8 ──▶ empacotamento ZIP + zipalign ──▶ apksigner
```

### Evolução real de tamanho e consumo de memória

É importante diferenciar **tamanho do APK em disco** de **memória em execução (PSS)** — o PSS inclui a fatia do motor WebView do sistema operacional carregada no processo:

| Artefato / Versão | Escopo | Tamanho do APK | Memória medida (PSS) | Hardware da medição |
| --- | --- | --- | --- | --- |
| Studio `v0.5.0` / `v0.6.0` *(histórico)* | Kiosk WebView, UDP discovery, watchdog, token ADB, BootReceiver | `20,4 KB` | `30,9–31,9 MB` PSS | Genesis GT-1440 (Android 4.2.2) |
| Studio `v0.6.1` / `v0.7.0` *(histórico)* | + Mouse Bridge TCP + `CursorOverlayView` em Canvas | `24,4 KB` | `31,4 MB` PSS | Genesis GT-1440 (Android 4.2.2) |
| **Studio `v0.7.1` (atual)** | + Telemetria real de bateria + controle físico de backlight (`1%` no `Sleep`) | **`28,4 KB`** | **`31,9 MB` PSS** (`32.694 kB`) | Genesis GT-1440 (Android 4.2.2, WebKit 534) |
| **Pocket `v0.8.0` (atual)** | App convencional (`minSdk=21`, `targetSdk=34`, v1+v2+v3) + `PocketRemoteClient` TCP | **`32,5 KB`** | **`83,4 MB` PSS** (`85.370 kB`) | Motorola Edge 60 Fusion (Android 17, Chromium 158 64-bit) |

Mais detalhes técnicos e instruções para usar chave própria de assinatura em [docs/ANDROID.md](docs/ANDROID.md).

---

## Mouse Bridge

O Genesis GT-1440 **não** funciona como um monitor virtual convencional. Em vez de capturar a tela do PC e comprimir vídeo sobre o Wi-Fi (o que sufocaria um tablet de 2013), o **Mouse Bridge** transmite apenas pequenos pacotes de coordenadas e cliques sobre um canal TCP local (`:47323`).

```mermaid
sequenceDiagram
    participant PC as PC Windows (WH_MOUSE_LL)
    participant MB as MouseBridgeServer (:47323)
    participant AND as Genesis APK (Java)
    participant WV as WebView (CardDeck Studio)

    Note over PC,MB: Custo zero em repouso (apenas RegisterHotKey Ctrl+Alt+G)
    AND->>MB: AUTH <token> (LAN-only)
    MB-->>AND: OK <session_id>
    PC->>MB: Atalho Ctrl+Alt+G (ativa captura WH_MOUSE_LL)
    MB->>AND: E <seq> <x> <y> (exibe CursorOverlayView)
    loop Coalescido a 30 Hz (sem fila acumulada)
        PC->>MB: Deltas relativos (dx, dy)
        MB->>AND: M <seq> <x> <y> (invalidação parcial do Canvas)
    end
    PC->>MB: Clique esquerdo (DOWN / UP)
    MB->>AND: D / U <seq> <x> <y>
    AND->>WV: webView.dispatchTouchEvent(MotionEvent)
    Note over PC,AND: Ctrl+Alt+Esc, queda Wi-Fi, suspensão ou timeout (2,5 s) liberam o mouse imediatamente
```

- **Segurança e recuperação:** o hook `WH_MOUSE_LL` só é instalado enquanto o mouse está capturado; o cursor nunca fica preso no tablet graças ao atalho de emergência (`Ctrl + Alt + Esc`), heartbeat bidirecional (`1 s` / timeout `2,5 s`), detecção de suspensão (`WM_POWERBROADCAST`) e `atexit`.
- **Cliques locais:** não usa injeção global no Android nem permissão `SYSTEM_ALERT_WINDOW`; despacha `MotionEvent` apenas dentro da própria `WebView`, preservando todas as validações, confirmações e autenticação.
- **Estado atual:** **Etapa 1 (atalho manual)** implementada e validada no Genesis (`RTT 16,0 ms`, `487` movimentos e `92` cliques em uso real). A **Etapa 2 (travessia automática pela borda do monitor)** está planejada para uma etapa futura.

### Mouse Bridge vs. Pocket Remote

| Aspecto | Mouse Bridge (`PC → Tablet`) | Pocket Remote (`Smartphone → PC`) |
| --- | --- | --- |
| **Direção** | Mouse físico do PC controla o painel do tablet | Touchscreen e teclado do celular controlam o PC |
| **Porta TCP (LAN-only)** | `47323` | `47324` |
| **Mecanismo no PC** | Captura `WH_MOUSE_LL` + `RegisterHotKey` | Injeção nativa `user32.SendInput` (`KEYEVENTF_UNICODE`) |
| **Permissão** | Habilitado em `config/mouse_bridge.json` ou `--enable-mouse-bridge` | Exige habilitação global **e** permissão individual `remote_input=true` |
| **Convivência** | Hook ignora eventos marcados `0x4344504B` (`LLMHF_INJECTED`) | Bloqueia mouse (`BUSY`) automaticamente se o Mouse Bridge estiver capturado |

Documentação técnica completa em [docs/MOUSE_BRIDGE.md](docs/MOUSE_BRIDGE.md) e [docs/CARDDECK_POCKET.md](docs/CARDDECK_POCKET.md).

---

## Hardware reaproveitado

| Dispositivo | SO / Plataforma | Características relevantes | Função no CardDeck | Estado de compatibilidade |
| --- | --- | --- | --- | --- |
| **Genesis GT-1440** *(~2013)* | Android `4.2.2` (API 17) | Tela `1280×800`, `758 MB` RAM, WebKit 534, touchscreen ruim, bateria LiFe degradada | **CardDeck Studio** — painel fixo de mesa com Mouse Bridge e controle de backlight | **Validado fisicamente** (`v0.7.1`, `31,9 MB` PSS) |
| **M5Stack Cardputer** | ESP32-S3 (Arduino / PlatformIO) | 8 MB Flash, tela integrada, teclado físico, USB-C + BLE | **CardDeck Physical** — controlador físico opcional USB/BLE | **Validado fisicamente** (backup de 8 MB preservado localmente; firmware `v0.6.0` compilado) |
| **Motorola Edge 60 Fusion** | Android `17` (API 37) | `1220×2712`, `arm64-v8a`, WebView Chromium `158` | **CardDeck Pocket** — validação de desenvolvimento mobile + Pocket Remote | **Validado fisicamente** (`v0.8.0`, `83,4 MB` PSS, touchpad/scroll validados ao vivo) |
| **Samsung Galaxy M20** | Android `8.1–10` (API 27–29) | Smartphone secundário previsto para uso cotidiano do Pocket | **CardDeck Pocket** — compatibilidade alvo (`minSdk=21`) | **Preparado, não validado fisicamente** *(falha de carga/USB no aparelho de testes)* |

---

## Instalação e primeiros passos

Resumo rápido para começar no **Windows** ou **Linux** (instruções detalhadas de Android SDK, compilação sem Gradle, Cardputer, UFW/firewall e desinstalação em **[docs/INSTALLATION.md](docs/INSTALLATION.md)**):

```powershell
# Windows — clonar e instalar o Companion permanente (sessão silenciosa no login)
git clone https://github.com/lulinucs/carddeck.git
cd carddeck
.\companion\manage.ps1 install

# Opcional: ativar Mouse Bridge e regras de firewall restritas à LAN (Admin)
.\companion\manage.ps1 install -EnableMouseBridge
.\companion\manage.ps1 firewall

# Compilar os APKs localmente (JDK 17 + Android SDK)
.\tablet\android-kiosk\build.ps1       # gera CardDeckDisplay.apk (Studio, minSdk=17)
.\pocket\android-pocket\build.ps1      # gera CardDeckPocket.apk  (Pocket, minSdk=21)

# Provisionar tablet (Studio) ou parear smartphone (Pocket) via PIN
.\tablet\provision_tablet.ps1 -Rebuild
.\companion\devices.ps1 pair -AllowRemote -Name "Meu Smartphone"
```

```bash
# Linux (Pop!_OS 24.04 / Ubuntu / Debian — PipeWire + MPRIS2 + X11)
./companion/linux/manage.sh install
./companion/linux/devices.sh pair --allow-remote --name "Meu Smartphone"
./tablet/android-kiosk/build.sh        # compila CardDeckDisplay.apk no Linux
```

Para executar a suíte de testes automatizados localmente:

```bash
# Linux
./companion/.venv/bin/python -m unittest discover -s tests -v
# Windows
.\companion\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## Compatibilidade

| Alvo | Estado | Observações |
| --- | --- | --- |
| **Windows 10 / 11** | **Validado** | Backend completo (áudio `pycaw`, mídia WinRT SMTC + capas Pillow, telemetria `NtQuerySystemInformation` + `nvml.dll`, macros, Mouse Bridge, Pocket Remote, serviço permanente). |
| **Linux (Pop!_OS 24.04 / X11 & PipeWire)** | **Validado (X11)** | Backend completo validado em hardware real: PipeWire/PulseAudio (`pulsectl` + fallback `pactl`), MPRIS2 D-Bus (`dbus-next` + fallback `playerctl`), telemetria (`psutil` + `hwmon` CPU temp real + `libnvidia-ml.so.1` + `/proc`), macros, Pocket Remote (X11 XTest Unicode PT-BR), Mouse Bridge (`XGrabPointer`/`XGrabKey`), `systemd --user` (`~38 MB` RAM) e build nativo de APK (`build.sh`). Entrada nativa Wayland (`xdg-desktop-portal`/`libei`) pendente. |
| **Android legado (`4.2.2`, API 17+)** | **Validado** | `CardDeckDisplay.apk` (Studio) validado no Genesis GT-1440 (`28,4 KB`, `31,9 MB` PSS). |
| **Android moderno (`5.0–17`, API 21–37)** | **Parcialmente validado** | `CardDeckPocket.apk` validado fisicamente no Android 17 (API 37); compatibilidade com Android 5–14 preparada via `minSdk=21`/`targetSdk=34`, aguardando validação em mais aparelhos. |
| **Navegadores na LAN** | **Suportado** | `/` (Studio) e `/pocket` (Pocket) abrem em navegadores locais; recursos nativos (backlight do tablet, Mouse Bridge overlay e TCP do Pocket Remote) exigem os respectivos APKs. |
| **M5Stack Cardputer** | **Validado** | Periférico opcional via USB HID/CDC e BLE HID/GATT (nenhuma tela do Studio ou Pocket depende dele). |

---

## Segurança e privacidade

- **Rede local apenas:** IPs externos (fora de loopback, RFC1918 ou link-local) recebem `403 Forbidden` no HTTP e são descartados no UDP/TCP.
- **Autenticação e controle de acesso:** cada dispositivo Pocket recebe um token próprio (armazenado como hash SHA-256), permissão explícita `remote_input` para controlar mouse/teclado e pode ser revogado instantaneamente via `.\companion\devices.ps1 revoke`. Endpoints administrativos respondem apenas em `127.0.0.1`.
- **Proteção de comandos:** `POST /api/cmd` exige header anti-CSRF, checagem `Origin`/`Referer`, rate limit por IP, allowlist fechada de ações e confirmação no servidor para macros destrutivas (`lock_screen`, etc.). Texto enviado pelo teclado remoto nunca é salvo nem logado.
- **Limitação honesta do Android legado:** o Android 4.2.2 não suporta pilhas TLS modernas sem alertas bloqueantes, portanto a comunicação local ocorre em HTTP/TCP sem criptografia dentro da rede Wi-Fi doméstica. **Nunca** exponha as portas `47321–47324` à internet nem utilize em redes públicas.

Veja mais detalhes em [SECURITY.md](SECURITY.md).

---

## Limitações conhecidas

- **Energia em tablets antigos na USB do PC:** portas USB comuns entregam até ~`500 mA`, enquanto um tablet LCD de 10" aceso consome ~`1.100–1.200 mA` (descarrega lentamente mesmo exibindo ícone de carga). Para uso contínuo na mesa, recomenda-se fonte de tomada `5V / 2A` — o CardDeck funciona 100% via Wi-Fi.
- **Barra de navegação no Android 4.2.2:** a API 17 é anterior ao *Immersive Sticky* (API 19), onde `HIDE_NAVIGATION` engolia o primeiro toque; o APK usa `SYSTEM_UI_FLAG_LOW_PROFILE` na API `< 19` (mantendo a barra escurecida em 3 pontinhos discretos para que todo primeiro toque atinja o botão imediatamente).
- **Temperatura da CPU no Windows:** reportada honestamente como `N/A` para evitar instalar drivers de kernel de terceiros (no Linux é lida nativamente via `/sys/class/hwmon`, ex.: `k10temp`).
- **Sessões multimídia sem *seek*:** alguns players/navegadores não reportam `is_playback_position_enabled` no Windows SMTC; nesses casos a barra exibe o progresso sem permitir clique para avançar.
- **Wayland puro e Galaxy M20:** no Linux, áudio/mídia/telemetria/serviço independem do servidor gráfico, mas Mouse Bridge e Pocket Remote foram validados em sessão **X11** (Wayland puro via `xdg-desktop-portal`/`libei` segue no roadmap); o Galaxy M20 ainda aguarda teste físico.
- **Mouse Bridge Etapa 2:** a transição é feita manualmente por atalho (`Ctrl + Alt + G`); travessia automática pela borda do monitor ainda não foi implementada.

Problemas comuns e soluções em [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md).

---

## Documentação complementar

- [docs/INSTALLATION.md](docs/INSTALLATION.md) — Instalação passo a passo, Android SDK, compilação e pareamento
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — Arquitetura multidispositivo e arbitragem de entrada
- [docs/ANDROID.md](docs/ANDROID.md) — Engenharia dos APKs Java puro sem Gradle e histórico de métricas
- [docs/REMOTE_DISPLAY.md](docs/REMOTE_DISPLAY.md) — Detalhes do CardDeck Studio e benchmarks de otimização
- [docs/MOUSE_BRIDGE.md](docs/MOUSE_BRIDGE.md) — Especificação técnica do Mouse Bridge (`PC → Tablet`)
- [docs/CARDDECK_POCKET.md](docs/CARDDECK_POCKET.md) — Detalhes do CardDeck Pocket e Pocket Remote (`Smartphone → PC`)
- [docs/PROTOCOL.md](docs/PROTOCOL.md) — Protocolo NDJSON v1 do Cardputer
- [docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md) — Como fazer backup e restaurar a flash de 8 MB do Cardputer
- [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) — Solução de problemas reais de hardware e rede
- [PROGRESS.md](PROGRESS.md) e [CHANGELOG.md](CHANGELOG.md) — Histórico completo de evolução e matriz de validação

---

## Roadmap

Possibilidades futuras em estudo (nenhuma delas iniciada nesta versão e sem promessa de data):

- **Mouse Bridge — Etapa 2:** travessia automática pela borda de múltiplos monitores com geometria Win32 e DPI-awareness.
- **Suporte nativo Wayland (Linux):** entrada remota e captura de mouse via `xdg-desktop-portal` / `libei` em sessões Wayland puras (X11 + PipeWire + MPRIS2 + `hwmon`/`NVML` já validados no Pop!_OS 24.04).
- **Widgets configuráveis e monitoramento de homelab:** blocos personalizáveis para serviços locais da rede.
- **Integração com assistentes pessoais / agentes:** visualização de status, notificações e cotas de ferramentas de IA (planejada como futura fase *Hermes*).
- **Novos dispositivos físicos:** expansão do perfil `CardDeck Physical` além do Cardputer.

---

## Contribuição

Se você tem um tablet antigo parado na gaveta, usa Linux no dia a dia ou gosta de mexer em software leve e hardware reaproveitado, testes, relatos de compatibilidade, correções e melhorias de documentação são muito bem-vindos. Confira [CONTRIBUTING.md](CONTRIBUTING.md) antes de abrir um PR.

---

## Licença

Este projeto é distribuído sob a **[Licença Lata — Liberdade Ainda que à Tardinha (Versão 0.3.1)](LICENSE)**.

> *“Sejam mais criativos. Façam seu próprio direito. Obra licenciada sobre a licença a Lata.”*

Leia o texto integral em [LICENSE](LICENSE) (incluindo a nota sobre bibliotecas e materiais de terceiros).

---

## Considerações finais

Muita coisa que a gente chama de "lixo eletrônico" só está rodando software que esqueceu como caber nela. O CardDeck nasceu da curiosidade de ver até onde dava para ir com um ESP32 parado na mesa e um tablet de 2013 que já não abria nem a página inicial de um navegador moderno — e acabou virando parte da minha rotina diária no computador.

Se este repositório te der vontade de tirar algum aparelho esquecido da gaveta e dar uma segunda vida útil para ele, o objetivo já valeu a pena.
