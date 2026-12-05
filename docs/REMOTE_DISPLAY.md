# CardDeck Remote Display & Control (`v0.6.0`)

Interface principal de controle e monitoramento do CardDeck, rodando em um tablet Android legado (**Genesis GT-1440**, Android `4.2.2` / API 17, `1280 × 800`, `758 MB` RAM) sobre rede Wi-Fi local, totalmente independente do M5Stack Cardputer e de Bluetooth.

## 1. Arquitetura e Fluxo Principal

- **Fluxo principal:** `Tablet Genesis ↔ HTTP LAN (:47321) ↔ Companion ↔ API nativa do SO` (Windows validado; Linux preparado).
- **Periférico opcional:** `Cardputer ↔ USB CDC / BLE GATT ↔ Companion` compartilha os mesmos serviços internos e estado, sem que o tablet dependa dele.
- **Execução desacoplada (zero bloqueio de comandos):**
  - Thread `carddeck-telemetry`: coleta escalonada (CPU/RAM/Rede `2 s`, GPU `nvml.dll` `3 s`, Top 8 processos via `NtQuerySystemInformation` `4 s`, Disco `15 s`).
  - Thread `carddeck-media`: polling WinRT SMTC (`0,8 s` + wake imediato após comandos) com capa de álbum em cache (atualizada apenas na troca de faixa).
  - Thread `carddeck-http` (`ThreadingHTTPServer`): `GET` lê snapshots em RAM (`~5 ms`, zero chamadas ao SO); `POST /api/cmd` executa direto no SO e devolve o estado real confirmado na mesma resposta (`~18 ms`).

### Endpoints HTTP (somente LAN, porta padrão `47321`)

| Rota | Método | Função |
|---|---|---|
| `/` | `GET` | Interface touch-first ES5 (emite cookie de sessão `HttpOnly` quando autenticado via `X-CardDeck-Token` ou loopback) |
| `/style.css`, `/app.js` | `GET` | Tema `DARK`/`LIGHT` sem Flexbox/Grid/CSS vars e cliente `XMLHttpRequest` ES5 |
| `/api/state` | `GET` | Estado em RAM (áudio, mixer, mídia, progresso, tema, blackout, presença opcional do Cardputer) |
| `/api/telemetry` | `GET` | Snapshot de telemetria real (CPU, GPU, RAM, disco, rede, temperaturas, uptime, top 8 processos) |
| `/api/static` | `GET` | Host, plataforma, versão e páginas de macros autorizadas (com flag `confirm`) |
| `/api/artwork?rev=N` | `GET` | Capa de álbum em cache na RAM (atualizada somente quando a faixa muda) |
| `/api/health` | `GET` | Sonda mínima para descoberta e watchdog |
| `/api/cmd` | `POST` | Comandos autorizados (autenticados, anti-CSRF, rate-limited, executados direto no SO) |

### Ações Permitidas em `POST /api/cmd` (Allowlist estrita)
- `media_play_pause`, `media_next`, `media_prev`
- `master_vol` (`delta`: `-25..25`), `master_mute`
- `app_vol` (`id`, `delta`: `-25..25`), `app_mute` (`id`), `app_pin` (`id`)
- `macro_run` (`id`, `confirmed`: obrigatório `true` no servidor para ações disruptivas como `lock_pc`)
- `display_cmd` (`toggle_theme`, `set_theme`, `toggle_blackout`, `set_blackout`, `toggle_view`, `overview`, `follow`, `set_screen`, `toggle_details`, `refresh`)

## 2. Desempenho Medido — Antes (`v0.5.0`) vs. Depois (`v0.6.0`)

Medições reais no PC Windows (`DESKTOP-K4OUCHU`, GTX 1650, ~310 processos) e no tablet Genesis GT-1440:

| Métrica | `v0.5.0` (Antes) | `v0.6.0` (Depois) | Melhoria |
|---|---|---|---|
| CPU média do companion | `21,93%` (`87,7%` de 1 núcleo) | **`0,90%`** (`3,6%` de 1 núcleo) | **24,4× menos CPU** |
| Coleta de processos | `1.973,2 ms` (`psutil.process_iter`) | **`11,1 ms`** (`NtQuerySystemInformation`) | **177,8× mais rápido** |
| Coleta de GPU | `112,6 ms` (`nvidia-smi` subprocess) | **`2,4 ms`** (`nvml.dll` direto) | **46,9× mais rápido** |
| `telemetry.poll()` completo | `1.939,4 ms` (thread de comandos!) | **`15,9 ms`** (thread separada, `0 ms` bloqueio) | **122× mais rápido** |
| `POST /api/cmd` `master_vol` | N/A (bloqueava até ~2 s) | **`17,8 ms`** no servidor (`~18 ms` E2E) | **< 20 ms** |
| 5× comandos consecutivos de volume | `128,4 ms` + travadas de até 2 s | **`88–121 ms`** total (`~24 ms`/toque) | **Sem travadas** |
| RAM do tablet (`com.carddeck.display`) | `31,9 MB` PSS (`32.698 kB`) | **`30,9 MB`** PSS (`31.685 kB`) | **Preservada** |
| Tamanho do APK quiosque | `20,4 KB` | **`20,4 KB`** (`minSdk=17`, zero deps) | **Preservado** |

## 3. Segurança HTTP e Riscos Residuais Documentados

### Proteções implementadas
- **Restrição estrita à LAN:** IPs fora de loopback/RFC1918/link-local recebem `403 Forbidden`.
- **Autenticação provisionada por USB ADB:** token aleatório de 128 bits salvo em `config/remote_token.local.json` (ignorado no Git), gravado nas `SharedPreferences` privadas do APK via `provision_tablet.ps1` e enviado no header `X-CardDeck-Token` durante o `GET /`, gerando cookie de sessão **`HttpOnly`** (`carddeck_sid`) — o token nunca é exposto no HTML/JS nem em `/api/static`.
- **Proteção anti-CSRF / Cross-Origin:** `POST /api/cmd` exige header customizado `X-CardDeck-Requested-With: CardDeckUI`, validação de `Origin`/`Referer` no mesmo host, zero headers CORS (`Access-Control-Allow-Origin` ausente) e rejeição de `OPTIONS`/`PUT`/`DELETE`.
- **Rate limiting por IP:** bucket de 25 rajadas / 12 req/s (`429 Too Many Requests`).
- **Sem execução arbitrária:** somente ações da allowlist e macros previamente cadastradas em `config/macros.json`; ações disruptivas exigem `confirmed: true` validado no servidor.
- **ADB apenas por USB** e firewall do Windows mantido 100% ativo (regras restritas a `LocalSubnet` / perfil `Private`).

### Riscos residuais conhecidos (Android 4.2.2 + HTTP LAN)
- **HTTP sem TLS na LAN:** o Android `4.2.2` (WebKit 534 / OpenSSL 1.0.1) não suporta TLS 1.3 nem certificados modernos sem aviso bloqueante. Assim, o tráfego circula em claro na rede Wi-Fi doméstica (protegida por WPA2/WPA3). **Nunca** exponha a porta `47321` à internet nem faça encaminhamento de portas no roteador.
- **Dispositivo legado:** mantenha o tablet dedicado à LAN doméstica; o APK bloqueia toda navegação externa fora do servidor CardDeck descoberto.

## 4. Descoberta UDP, IP Dinâmico e APK Quiosque (`20,4 KB`)

- O companion responde a `CARDDECK_DISCOVER_V1` na porta UDP `47322`.
- O APK ([tablet/android-kiosk/](../tablet/android-kiosk/)) atua como *Home Launcher*, `BootReceiver`, watchdog e cliente WebView com toque habilitado para botões grandes (sem swipe/zoom/long-press).
- Em caso de mudança de IP por DHCP ou boot com o PC desligado, o overlay nativo escuro redescobre o novo IP automaticamente via UDP `47322` e reconecta sem intervenção humana.
- **Opcional:** configurar reserva DHCP no roteador (`192.168.0.1`) para o MAC do PC garante IP fixo adicional na LAN.

## 5. Limitações Remanescentes Conhecidas
- **Barra de navegação do Android 4.2.2:** por limitação da API 17 (anterior ao *Immersive Sticky* da API 19), tocar na tela faz a barra de navegação inferior aparecer brevemente (~1,5–3 s) até o APK ocultá-la novamente. O layout foi dimensionado para que os botões de paginação permaneçam acessíveis mesmo durante esse intervalo.
- **Temperatura da CPU no Windows:** reportada honestamente como `N/A` (sem driver de kernel extra).
- **Linux / Pop!_OS 24.04:** arquitetura de backend e serviço `systemd --user` preparada, porém ainda **não validada** em hardware Linux real.
