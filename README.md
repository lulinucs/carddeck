# CardDeck

Plataforma **multiplataforma (Windows validado; arquitetura Linux / Pop!_OS 24.04 preparada)** de controle e monitoramento do computador com identidade retrô CRT / LCD industrial.

- **Ecossistema modular (`v0.8.0`):**
  - **CardDeck Companion:** backend central único no computador (HTTP `:47321`, UDP `:47322`, Mouse Bridge `:47323`, Pocket Remote `:47324`).
  - **CardDeck Studio (`/`):** painel estacionário no tablet `Genesis GT-1440 (1280 × 800, Android 4.2.2)` com `CardDeckDisplay.apk` (`28,4 KB`, `minSdk=17`).
  - **CardDeck Pocket (`/pocket`):** controle remoto portátil para smartphones Android (`CardDeckPocket.apk`, `32,5 KB`, `minSdk=21`, `targetSdk=34`, aplicativo convencional não-intrusivo) com Touchpad Virtual + Teclado Remoto nativo via `SendInput`.
  - **CardDeck Physical:** periférico físico opcional `M5Stack Cardputer (ESP32-S3)` com firmware único agnóstico de SO (`USB HID/CDC` e `BLE HID/GATT`).

## Estado Atual — Ecossistema Multi-Dispositivo & CardDeck Pocket `v0.8.0`

- **CardDeck Pocket (`v0.8.0` — validado no Motorola Edge 60 Fusion, Android 17 / API 37; preparado para Galaxy M20):**
  - Aplicativo Android convencional em **Java puro sem dependências externas** ([pocket/android-pocket/](pocket/android-pocket/), **`32,5 KB`**, reutilizando diretamente `ServerDiscovery.java`), sem alterar launcher, boot ou configurações globais do smartphone.
  - Interface mobile-first (`/pocket`, bundle de **`88,5 KB`**) com navegação inferior, uso com uma mão, suporte retrato e paisagem (suporte de mesa), **Overview**, **Media** (capas + timeline seekable), **Mixer** (sliders coalescidos + toque), **Macros** (Stream Deck portátil com confirmação), **System** (mesmo cache de telemetria) e **Pocket Remote** (touchpad virtual + teclado remoto Unicode PT-BR via `SendInput` em TCP `:47324` com arbitragem anti-loop frente ao Mouse Bridge).
  - Registro individual multi-dispositivo ([companion/devices.ps1](companion/devices.ps1)): tokens individuais com hash SHA-256, pareamento por PIN de 6 dígitos (ou USB ADB via [pocket/provision_pocket.ps1](pocket/provision_pocket.ps1)), permissão explícita `remote_input`, preferências independentes por aparelho e revogação instantânea — preservando 100% de retrocompatibilidade com o Genesis GT-1440. Detalhes em [docs/CARDDECK_POCKET.md](docs/CARDDECK_POCKET.md).
- **Companion permanente em segundo plano (Windows):** serviço silencioso (`pythonw.exe`) na sessão do usuário via Agendador de Tarefas ([companion/manage.ps1](companion/manage.ps1)), com inicialização automática no login, reinicialização automática em falhas, instância única (`CreateMutexW` / `flock`), logs rotativos (`1 MB × 3`) e CPU média de **`0,52%`** (`75,3 MB` RAM).
- **Auditoria e otimização de desempenho (antes vs. depois no Windows):**
  - CPU do companion em execução: **`21,93%` → `0,70%`** (**31× menos CPU**).
  - Coleta de processos: **`1.973 ms` → `11,1 ms`** (`NtQuerySystemInformation` — **178× mais rápido**).
  - Coleta de GPU: **`112,6 ms` → `2,4 ms`** (`nvml.dll` direto, com fallback `nvidia-smi` — **47× mais rápido**).
  - Execução de comando de volume via HTTP (`POST /api/cmd`): **`17,8 ms`** no servidor.
- **Interface CardDeck Studio (`1280 × 800`, Android `4.2.2` / WebKit legado — zero frameworks):**
  - **Bento Grid assimétrico** com controle imediato no Overview (Media Hero com capa otimizada `~21 KB JPEG`, progresso com interpolação suave + click-to-seek real via SMTC, Quick Mixer, System Vitals 2×2 e Quick Macros 2×3) + 4 visões expandidas dedicadas e relógio/data sincronizados pelo companion (corrigindo o fuso antigo do Android 4.2.2).
  - **Temas `Dark` (Obsidian Studio), `Light` (Matte Paper) e `Retro` (CRT)** + **4 cores de destaque** (`Amber`, `Mint`, `Red`, `Blue`) persistentes em `config/display_prefs.json`.
  - APK quiosque próprio ([tablet/android-kiosk/](tablet/android-kiosk/), **`24,4 KB`**, zero dependências externas, **`31,4 MB` RAM PSS**, inalterado nesta sprint), descoberta automática UDP `47322`, autenticação local por token/cookie `HttpOnly` HMAC persistente e **Mouse Bridge nativo (Etapa 1)** (`Ctrl + Alt + G` / emergência `Ctrl + Alt + Esc` — [docs/MOUSE_BRIDGE.md](docs/MOUSE_BRIDGE.md)).
- **Backup de fábrica do Cardputer (8 MB):** preservado localmente e validado por SHA-256 + `esptool verify_flash` ([docs/BACKUP_RESTORE.md](docs/BACKUP_RESTORE.md)).

## Gerenciamento Permanente do Companion

### Windows (validado)

```powershell
# Instalar no Agendador de Tarefas (sessão silenciosa no login + auto-restart):
.\companion\manage.ps1 install

# Opcional: instalar com Bluetooth ou Cardputer totalmente desativados:
.\companion\manage.ps1 install -NoBluetooth
.\companion\manage.ps1 install -NoCardputer

# Operação diária:
.\companion\manage.ps1 status
.\companion\manage.ps1 restart
.\companion\manage.ps1 stop
.\companion\manage.ps1 start
.\companion\manage.ps1 logs -Tail 50
.\companion\manage.ps1 update      # preserva config/
.\companion\manage.ps1 firewall    # cria regras LAN-only (LocalSubnet) como Admin
.\companion\manage.ps1 uninstall
```

### Linux / Pop!_OS 24.04 (`systemd --user` — arquitetura preparada, ainda não validada em hardware Linux)

```bash
./companion/linux/manage.sh install
./companion/linux/manage.sh status
./companion/linux/manage.sh logs
./companion/linux/manage.sh update
```

## Provisionamento do Tablet Genesis GT-1440 via ADB

```powershell
# Diagnóstico somente leitura:
.\tablet\inspect_tablet.ps1

# Compilar APK quiosque (minSdk=17, ~20 KB), provisionar token local via USB e iniciar:
.\tablet\provision_tablet.ps1 -Rebuild
```

Detalhes de segurança, descoberta UDP, IP dinâmico e benchmarks em [docs/REMOTE_DISPLAY.md](docs/REMOTE_DISPLAY.md).

## Mapa de Teclas do Cardputer (Periférico Opcional — `v0.6.0`)

| Tecla | Função |
| --- | --- |
| `1` – `4` | Alterna entre `MEDIA`, `MIXER`, `MACROS` e `SYSTEM` |
| `Tab` / `Fn + ,` / `Fn + /` | Próximo / modo anterior |
| `Q` / `W` | `MEDIA`: volume HID; `MIXER`: volume do canal; `MACROS`: slots `01`/`02` |
| `E` / `S` / `A` / `D` | `MEDIA`: faixas (`A`/`D`); `MIXER`: seleção; `MACROS`: slots `03..06`; `SYSTEM`: subpágina |
| `Espaço` / `M` / `F` / `R` | Play/Pause, Mute, Fixar favorito (`*`), Sincronizar |
| `Fn + T` (ou `Fn + B`) | Alternar transporte HID (`USB` ↔ `BLE`, salvo na NVS) |
| `Fn + X` (2× em 4 s) | Remover pareamentos BLE salvos |
| `Fn + -` / `Fn + =` | Brilho da tela do Cardputer (salvo na NVS) |
| `Fn + O` / `Fn + H` | Remote Display: alternar `OVERVIEW` ↔ `FOLLOW` / voltar ao `OVERVIEW` |
| `Fn + P` / `Fn + L` / `Fn + R` | Remote Display: Blackout por software / alternar tema `DARK`↔`LIGHT` / refresh |

## Estrutura do Repositório

```text
CardDeck/
├── companion/                  # Serviço Companion multiplataforma + gerenciadores permanentes
│   ├── manage.ps1              # Instalação/gerenciamento Windows (Task Scheduler + pythonw.exe)
│   ├── devices.ps1             # Pareamento PIN, permissões remote_input e revogação de dispositivos
│   ├── linux/                  # systemd --user + manage.sh (preparado para Linux)
│   └── carddeck_companion/     # Serviços, registro multi-dispositivo, HTTP, Pocket Remote, UI Studio & Pocket
├── tablet/                     # Scripts ADB e código-fonte do APK quiosque Studio (minSdk=17, 28,4 KB)
├── pocket/                     # Scripts ADB não-intrusivos e APK convencional Pocket (minSdk=21, 32,5 KB)
├── firmware/                   # Firmware único agnóstico de SO para M5Stack Cardputer (v0.6.0)
├── config/                     # macros.json, favoritos e preferências locais preservadas
├── docs/                       # ARCHITECTURE.md, PROTOCOL.md, REMOTE_DISPLAY.md, BACKUP_RESTORE.md
├── tests/                      # 16 testes unitários (protocolo, backends, API HTTP, auth, lock)
├── CHANGELOG.md                # Histórico de versões e releases
└── PROGRESS.md                 # Decisões técnicas, benchmarks e matriz de validação
```

## Roadmap

- **Fases 1–4 (`v0.1.0`–`v0.4.0`):** CardDeck Core, BLE HID, Audio Mixer, Macros, System Monitor e BLE GATT — concluídas.
- **Fase 4.5 (`v0.5.0`):** Remote Display passivo + APK quiosque Android 4.2.2 — concluída (`tag v0.5.0`).
- **Consolidação (`v0.6.0`):** Auditoria de desempenho (**24× menos CPU**, **< 20 ms** em comandos), independência total do Cardputer, Remote Display interativo touch-first (`DARK`/`LIGHT`), autenticação local, remoção temporária do Hermes e serviço permanente — **concluída**.
- **Próxima etapa — Fase 5 (Hermes):** integração real do painel de agentes, cotas e notificações.
- **Fase Linux (Pop!_OS 24.04):** implementação completa e validação real em hardware Linux (`PipeWire`, `MPRIS`, `systemd --user`).
