# CardDeck Mouse Bridge (`v0.6.1` — Etapa 1: Protótipo por Atalho Manual)

Canal nativo de baixa latência que permite controlar o dashboard do tablet **Genesis GT-1440 (Android 4.2.2)** diretamente com o **mouse físico do computador**, sem precisar tocar na tela do tablet, sem root, sem ADB em rede e sem dependências externas.

> **Estado atual:** **Etapa 1 (Atalho Manual — MVP)** implementada e pronta para validação física. A **Etapa 2 (travessia automática de borda entre monitores)** está deliberadamente congelada até a validação física da Etapa 1 com o usuário.

## 1. Como Habilitar e Usar

O Mouse Bridge é **opcional e desativado por padrão** em [config/mouse_bridge.json](../config/mouse_bridge.json) (`"enabled": false`).

Para habilitar no serviço permanente do Windows:
```powershell
.\companion\manage.ps1 install -EnableMouseBridge
```
Ou pela CLI direta:
```powershell
.\companion\.venv\Scripts\python.exe -m carddeck_companion --enable-mouse-bridge
```
Para desativar completamente:
```powershell
.\companion\manage.ps1 install
```

### Atalhos Padrão (configuráveis em `config/mouse_bridge.json`, com fallback automático)
- **Alternar controle PC ↔ Tablet:** `Ctrl + Alt + G` *(G de Genesis)*
- **Atalho de emergência (libera o mouse de volta para o PC imediatamente, mesmo sem conexão com o tablet):** `Ctrl + Alt + Esc`

## 2. Arquitetura (Etapa 1)

### Lado PC (Windows — `backends/windows/mouse_capture.py`)
- **Zero custo quando inativo:** usa apenas `RegisterHotKey` do Win32; o hook `WH_MOUSE_LL` **não é instalado** enquanto o Mouse Bridge está inativo.
- **Quando ativo (`Ctrl + Alt + M`):**
  - Salva a posição atual do cursor no PC, fixa o ponteiro em uma âncora interna da tela e instala `WH_MOUSE_LL` na thread dedicada de mensagens Win32.
  - Calcula deltas relativos `(dx, dy)` sem travar em bordas do monitor, normaliza para `[0..10000]` no tablet e **suprime** movimentos e cliques no Windows (zero cliques involuntários no desktop).
  - Ao liberar (`Ctrl + Alt + M`, `Ctrl + Alt + Esc`, queda de heartbeat/Wi-Fi, suspensão `WM_POWERBROADCAST` ou encerramento do processo), desinstala `WH_MOUSE_LL` e restaura o cursor na posição original do PC.

### Canal de Baixa Latência (`companion/carddeck_companion/mouse_bridge.py`)
- Canal **TCP persistente dedicado (`TCP_NODELAY=1`, porta `47323`, somente LAN)**, totalmente independente do polling HTTP do dashboard.
- Iniciado pelo próprio tablet após descobrir o IP do PC via UDP `47322` e detectar `mouse_bridge_port` em `/api/health`.
- **Coalescência de movimentos:** deltas rápidos são coalescidos em RAM e enviados a no máximo `30 Hz` (ajustável `15..60 Hz` em `config/mouse_bridge.json`), sem filas acumuladas de movimentos antigos.
- **Cliques imediatos e ordenados:** eventos `D` (down) e `U` (up) são enviados imediatamente com posição exata e sequência monotônica.
- **Heartbeat bidirecional (`P` / `A` a cada `1,0 s`, timeout `2,5 s`)** e liberação imediata (`R`) se o APK perder foco.

### Lado Android 4.2.2 (`tablet/android-kiosk/`)
- **`CursorOverlayView.java`:** view transparente filha do próprio `FrameLayout` do app (**zero permissão `SYSTEM_ALERT_WINDOW`**), oculta (`GONE`) quando inativa, com invalidação parcial (`dirty rect` de `36×36 px`) para **nunca redesenhar a WebView** durante a movimentação.
- **`MouseBridgeClient.java`:** despacha `MotionEvent.ACTION_DOWN` e `ACTION_UP` **localmente dentro da `WebView`** (`webView.dispatchTouchEvent`, sem injeção global Android), preservando autenticação `HttpOnly`, anti-CSRF, confirmações de ações sensíveis, bloqueio de navegação externa e coexistência com o touchscreen físico.

## 3. Segurança e Recuperação

- **Restrito à LAN:** IPs externos são rejeitados antes do handshake.
- **Autenticação por token (não apenas IP):** exige `AUTH <token>` usando o token de 128 bits provisionado via USB ADB (`config/remote_token.local.json`), validado por `hmac.compare_digest`.
- **Sem comandos arbitrários ou JS remoto:** o protocolo aceita exclusivamente coordenadas normalizadas validadas (`0..10000`) e estados de botão (`E`, `M`, `D`, `U`, `X`, `P`).
- **Recuperação garantida:** queda de Wi-Fi, fechamento do APK, timeout de heartbeat (`2,5 s`), suspensão do PC, encerramento/crash do companion ou `Ctrl + Alt + Esc` devolvem o controle do mouse imediatamente ao PC.

## 4. Compatibilidade Futura com Linux

A captura de entrada foi isolada via contrato `MouseCaptureBackend` (`backends/base.py`) com scaffold em `backends/linux/mouse_capture.py`. Em uma futura etapa Linux:
- **X11:** poderá usar `XGrabPointer` / `XWarpPointer`.
- **Wayland (Pop!_OS COSMIC / GNOME):** deverá utilizar protocolos sancionados pelo compositor (`xdg-desktop-portal` InputCapture / `libei`), sem contornar fronteiras de segurança. **Ainda não implementado nem validado em Linux.**
