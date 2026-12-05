# CardDeck Remote Display

Extensão oficial do CardDeck (`v0.5.0`) que reaproveita um tablet Android legado (**Genesis GT-1440**, Android `4.2.2` / API 17, `1280×800`, `758 MB` RAM) como **display auxiliar permanente, passivo e somente leitura**, controlado exclusivamente pelo M5Stack Cardputer.

## 1. Arquitetura

- **Fonte única de verdade:** o servidor HTTP leve (`RemoteDisplayServer`, `ThreadingHTTPServer`) roda embarcado no mesmo processo do `carddeck-companion` (`companion/carddeck_companion/remote_display.py`), lendo exatamente o mesmo `SharedDisplayState` atualizado pelos backends multiplataforma (Windows e Linux). Não existe coleta duplicada nem serviço paralelo.
- **Controlador físico principal:** M5Stack Cardputer (USB HID/CDC ou 100% sem fio via BLE HID + BLE GATT NUS).
- **Terminal passivo de exibição:** tablet na rede Wi-Fi local (LAN), consumindo apenas endpoints `GET`/`HEAD` somente leitura. Sem controles touchscreen, sem serviços externos, sem nuvem e sem dependências frontend externas.

### Endpoints HTTP (somente LAN, porta padrão `47321`)

| Rota | Intervalo de Polling | Conteúdo |
|---|---|---|
| `GET /` | Carga inicial | Dashboard HTML5 compatível com navegadores legados (ES5, sem Grid/Flexbox/CSS vars/Fetch) |
| `GET /style.css` | Carga inicial | Folha de estilo retrô CRT verde-fósforo / âmbar (`1280×800` landscape) |
| `GET /app.js` | Carga inicial | Cliente `XMLHttpRequest` ES5 com backoff progressivo, detecção de dados desatualizados e mutação mínima de DOM |
| `GET /api/state` | `750 ms` | Estado multimídia, volume master, mixer de apps, conexão do Cardputer, tela ativa, modo (`OVERVIEW`/`FOLLOW`), `blackout`, `show_details`, `refresh_seq` |
| `GET /api/telemetry` | `2500 ms` | Telemetria real (CPU, GPU, RAM, disco, rede, temperaturas, uptime, top processos) |
| `GET /api/static` | Sob demanda / versão | Informações estáticas (host, plataforma, versão, páginas de macros autorizadas) |
| `GET /api/health` | Sonda / descoberta | Resposta mínima `{ok, service, ver, port, ips}` para probe/descoberta |

### Descoberta Automática em LAN (UDP porta `47322`)

- O companion responde a datagramas UDP `CARDDECK_DISCOVER_V1` enviados em broadcast/unicast na LAN (`47322`) com um JSON contendo `service`, `ver`, `port` (`47321`), `host` e lista de `ips` locais (IP primário primeiro).
- Permite descoberta e redescoberta automática mesmo quando o endereço IP do PC muda por DHCP, sem depender de mDNS no Android 4.2.2 (que não resolve `.local` de forma confiável no `WebView` nem no Firefox 68 legado).

## 2. Controles pelo Cardputer (zero toque no tablet)

Todos os comandos do Remote Display são acionados no Cardputer sem alterar os atalhos existentes:

| Combinação | Ação |
|---|---|
| `1`..`5` | Muda a tela do Cardputer e atualiza imediatamente o tablet quando em modo `FOLLOW` |
| `Fn + O` | Alterna o tablet entre `OVERVIEW` (visão geral completa) e `FOLLOW` (espelha tela ativa do Cardputer em destaque) |
| `Fn + H` | Retorna imediatamente o tablet para `OVERVIEW` |
| `Fn + P` | Ativa/desativa **tela preta de descanso por software** (overlay `#000000`) |
| `Fn + I` | Alterna exibição de informações detalhadas (processos e barra de macros) |
| `Fn + R` | Solicita atualização imediata do estado e recarga de metadados estáticos |

> **Importante — Tela preta por software vs. desligamento físico:** `Fn + P` renderiza uma tela preta total por software no dashboard. **Não** desliga o backlight físico do LCD, **não** controla o brilho do hardware nem reinicia/desliga o tablet remotamente. Não expomos ADB pela rede para tentar emular controle de energia.

## 3. Descoberta de Servidor e IP Dinâmico

### Por que não depender de mDNS (`carddeck.local`) no Android 4.2.2?
- O Android `4.2.2` (Jelly Bean, API 17) **não** faz resolução mDNS transparente na pilha `getaddrinfo()` usada por navegadores (`Firefox 68` / `WebView`).
- Por isso, a estratégia robusta combina **duas camadas complementares**:
  1. **Descoberta ativa via UDP LAN (`47322`) + último IP salvo** (usada pelo app quiosque nativo mínimo em `tablet/android-kiosk/`, redescobrindo automaticamente se o IP do PC mudar ou se o PC ligar depois do tablet).
  2. **Reserva DHCP no roteador (opcional, recomendada para estabilidade máxima):** fixar o MAC do PC no servidor DHCP do roteador (`192.168.0.1`) garante IP estável na LAN mesmo sem broadcast UDP.

### Como configurar Reserva DHCP no roteador (opcional)
1. Acesse o painel administrativo do roteador em `http://192.168.0.1`.
2. Abra **DHCP / Reserva de Endereço / IP Estático por MAC**.
3. Associe o endereço MAC da placa `Wi-Fi 4` do computador ao IP atual (ex.: `192.168.0.27`).
4. Salve e aplique. Nenhuma alteração de rede é feita automaticamente no PC ou no roteador pelo CardDeck.

## 4. Diagnóstico Real do Hardware Alvo (Genesis GT-1440 via ADB)

Coletado via `tablet/inspect_tablet.ps1`:

- **Modelo:** Genesis `GT-1440` (SoC Allwinner / `softwinner`)
- **Sistema:** Android `4.2.2` (Jelly Bean, **API / SDK 17**)
- **Arquitetura:** `armeabi-v7a`
- **Tela:** `1280 × 800` nativo landscape (`density 160` = `1.0x`, `60 Hz`)
- **Memória:** `758 MB` RAM utilizáveis | `/data` `1009 MB` (`692 MB` livres) | `/sdcard` `4 GB` livres
- **Bateria:** `LiFe`, saúde OK (`3705 mV`, `30.0 °C`), carregamento USB funcional
- **Navegadores instalados:** `org.mozilla.firefox` `68.11.0` (Fennec ESR) e `com.android.browser` `4.2.2` (WebKit 534.30)

### Limitações Reais do Android 4.2.2 e Decisão de Quiosque
- O Android 4.2.2 **não** possui *Immersive Sticky Mode* (introduzido no Android 4.4 / API 19), mas suporta `FLAG_FULLSCREEN`, `FLAG_KEEP_SCREEN_ON`, `SYSTEM_UI_FLAG_HIDE_NAVIGATION` + `SYSTEM_UI_FLAG_LOW_PROFILE`, orientação horizontal travada e `settings put global stay_on_while_plugged_in 7`.
- O `Firefox 68.11.0` foi testado ao vivo via ADB e descartado como solução principal de quiosque: mantém barra de abas/endereço, exibe popups modais, não atua como *Home Launcher*, não inicia no boot e não faz descoberta UDP de IP dinâmico.
- **Solução implementada e validada no hardware:** APK mínimo próprio e aberto ([tablet/android-kiosk/](../tablet/android-kiosk/), **~20 KB**, `minSdk=17`, zero dependências externas), compilado localmente via `tablet/android-kiosk/build.ps1` e provisionado via `tablet/provision_tablet.ps1`:
  - Atua como **Home Launcher dedicado** (`CATEGORY_HOME`) + receptor `BOOT_COMPLETED`.
  - Tela cheia real sem barra de status, sem barra de navegação e sem barra de endereço (`1280×800` úteis).
  - Descoberta ativa UDP LAN (`47322`, broadcast direcionado + global) + persistência do último IP válido + redescoberta automática quando o IP do PC muda por DHCP.
  - Watchdog nativo que exibe tela escura retrô de recuperação quando o servidor está offline antes mesmo do boot — nunca exibe página de erro do navegador.
  - WebView somente leitura (toques consumidos, navegação externa bloqueada estritamente para fora da LAN descoberta).

### Scripts Reutilizáveis (`tablet/`)
- `tablet/inspect_tablet.ps1`: diagnóstico somente leitura via ADB.
- `tablet/android-kiosk/build.ps1`: compila e assina (v1+v2, API 17) `CardDeckDisplay.apk` localmente com JDK 17 + Android SDK.
- `tablet/provision_tablet.ps1`: aplica configurações não destrutivas via ADB (tela sempre ligada carregando, horizontal travado, brilho confortável, Wi-Fi sempre ativo, notificações silenciosas), instala o APK e inicia o quiosque.

## 5. Segurança

- **Apenas rede local (LAN):** toda requisição HTTP cujo IP de origem não seja loopback (`127.0.0.0/8`, `::1`) ou rede privada (`10/8`, `172.16/12`, `192.168/16`, `169.254/16`) recebe `403 Forbidden`.
- **Somente leitura:** métodos diferentes de `GET`/`HEAD` retornam `405 Method Not Allowed`. Não existe endpoint de comando, shell ou controle remoto via HTTP.
- **Sem exposição à internet:** sem port forwarding, sem túneis públicos, sem envio de tokens ou credenciais de IA.
- **ADB apenas por USB:** ADB não é habilitado permanentemente via TCP/IP.
- **Sem modificações destrutivas no tablet:** sem root, sem desbloqueio de bootloader, sem factory reset e sem instalação de APKs de terceiros desconhecidos.
