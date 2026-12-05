# CardDeck

Plataforma **multiplataforma (Windows validado; arquitetura Linux / Pop!_OS 24.04 preparada)** de controle e monitoramento do computador com identidade retrô CRT / LCD industrial.

- **Fluxo principal (`v0.6.0`):** `PC ↔ Companion ↔ Tablet Genesis (1280 × 800, Android 4.2.2)` — operação 100% independente, rápida e autônoma, sem depender de Bluetooth nem do Cardputer.
- **Periférico opcional e independente:** `M5Stack Cardputer (ESP32-S3)` com firmware único agnóstico de SO (`USB HID/CDC` e `BLE HID/GATT`).

## Estado Atual — Consolidação `v0.6.0`

- **Companion permanente em segundo plano (Windows):** serviço silencioso (`pythonw.exe`) na sessão do usuário via Agendador de Tarefas ([companion/manage.ps1](companion/manage.ps1)), com inicialização automática no login, reinicialização automática em falhas, instância única (`CreateMutexW` / `flock`) e logs rotativos (`1 MB × 3`).
- **Auditoria e otimização de desempenho (antes vs. depois no Windows):**
  - CPU do companion em execução: **`21,93%` → `0,90%`** (**24,4× menos CPU**).
  - Coleta de processos: **`1.973 ms` → `11,1 ms`** (`NtQuerySystemInformation` em syscall única — **178× mais rápido**).
  - Coleta de GPU: **`112,6 ms` → `2,4 ms`** (`nvml.dll` direto, com fallback `nvidia-smi` — **47× mais rápido**).
  - Telemetria completa: **`1.939 ms` (bloqueante) → `15,9 ms` em thread separada (0 ms de bloqueio)**.
  - Execução de comando de volume via HTTP (`POST /api/cmd`): **`17,8 ms` no servidor** (**< 20 ms** ponta a ponta).
- **Remote Display interativo touch-first (`1280 × 800`, Android `4.2.2` / API 17):**
  - APK quiosque próprio ([tablet/android-kiosk/](tablet/android-kiosk/), **`24,4 KB`**, zero dependências externas, **`31,4 MB` RAM PSS**), descoberta automática UDP `47322`, recuperação offline nativa e autenticação local provisionada via USB ADB (cookie `HttpOnly` + anti-CSRF + rate limit).
  - **Mouse Bridge nativo (Etapa 1 — opcional, desativado por padrão):** canal TCP autenticado de baixa latência (`:47323`, `30 Hz` coalescido, cliques ordenados via `MotionEvent` local na WebView e cursor nativo em overlay sem permissões especiais). Ative com `.\companion\manage.ps1 install -EnableMouseBridge` e alterne com `Ctrl + Alt + G` (emergência: `Ctrl + Alt + Esc`). Veja [docs/MOUSE_BRIDGE.md](docs/MOUSE_BRIDGE.md).
  - **4 telas reais** (Hermes adiado para a próxima sprint):
    1. **Media Deck:** capa do álbum em cache, progresso, volume master e 6 botões grandes (`PREV`, `PLAY/PAUSE`, `NEXT`, `-5%`, `MUTE`, `+5%`) via WinRT SMTC / Win32 direto.
    2. **Audio Mixer:** Master + apps paginados (ordem estável, `-5%`, `+5%`, `MUTE`).
    3. **System Monitor:** CPU, GPU, RAM, Disco, Rede, Temperaturas, Uptime e Top 8 processos em tela cheia.
    4. **Macros:** grade 2×3 paginada ([config/macros.json](config/macros.json)) com execução direta no companion e confirmação explícita para ações disruptivas (`LOCK PC`).
  - **Temas `DARK` (CRT) e `LIGHT` (LCD industrial diurno anti-reflexo)** com troca instantânea sem recarregar e persistência em `config/display_prefs.json`, além de blackout por software dispensável com toque simples.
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
│   ├── linux/                  # systemd --user + manage.sh (preparado para Linux)
│   └── carddeck_companion/     # Serviços, protocolo v1, HTTP autenticado, UI web ES5 e backends
├── tablet/                     # Scripts ADB e código-fonte do APK quiosque (minSdk=17, 20 KB)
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
