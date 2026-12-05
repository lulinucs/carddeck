# CardDeck Companion Protocol (v1)

Protocolo bidirecional versionado entre o **M5Stack Cardputer (CardDeck)** e o **serviço companion em Python (Windows)**.

## Transporte

O protocolo v1 é idêntico sobre dois transportes com seleção automática no companion (zero Wi-Fi, IP ou DNS):

- **USB CDC (cabo, prioritário quando conectado):** `Serial`, 115200 bps, 8N1, coexistindo com USB HID no dispositivo composto (`VID_303A&PID_1001`, interface CDC `MI_01` no Windows / `:1.1` no Linux).
- **BLE GATT Companion Service (sem cabo, automático quando desconectado do USB):** serviço Nordic UART Service (NUS) criptografado ao lado do BLE HID no mesmo servidor BLE `CardDeck` (`bleak` multiplataforma: WinRT no Windows + BlueZ no Linux):
  - Service UUID: `6E400001-B5A3-F393-E0A9-E50E24DCCA9E`
  - RX Characteristic (PC → CardDeck, Write/WriteNR criptografada): `6E400002-B5A3-F393-E0A9-E50E24DCCA9E`
  - TX Characteristic (CardDeck → PC, Notify criptografada): `6E400003-B5A3-F393-E0A9-E50E24DCCA9E`
- **Formato:** NDJSON (um objeto JSON compacto em UTF-8 por linha, terminado por `\n`, fragmentado automaticamente pelo MTU no BLE).
- **Limite de linha:** 2048 bytes. Linhas maiores, JSON malformado ou versões incompatíveis são descartados com segurança.
- **Keepalive e timeout:**
  - O companion envia `state` em qualquer alteração de áudio/mídia e periodicamente a cada `2 s`.
  - O firmware marca o companion como `OFFLINE` após `6 s` sem mensagens válidas, limpando imediatamente dados em cache para nunca exibir informações desatualizadas.

## Envelope Comum

Toda mensagem contém:

- `"v"`: versão inteira do protocolo (`1`).
- `"t"`: tipo da mensagem (string curta).

## Mensagens: Companion → CardDeck

### `hello`
```json
{"v":1,"t":"hello","app":"carddeck-companion","ver":"0.3.0"}
```

### `ping`
```json
{"v":1,"t":"ping"}
```

### `state`
Snapshot compacto de volume geral, metadados de reprodução (Windows SMTC) e sessões de áudio ativas (agrupadas por processo, com favoritos fixados no topo):

```json
{
  "v": 1,
  "t": "state",
  "m": {"vol": 64, "mute": false},
  "now": {"st": "PLAY", "title": "Song Title", "artist": "Artist", "app": "Spotify"},
  "apps": [
    {"id": "spotify.exe", "name": "Spotify", "vol": 85, "mute": false, "pin": true},
    {"id": "firefox.exe", "name": "Firefox", "vol": 70, "mute": false, "pin": false}
  ]
}
```

Campos:
- `m.vol`: inteiro `0..100` (ou `-1` se indisponível).
- `m.mute`: booleano.
- `now.st`: `"PLAY"`, `"PAUSE"`, `"STOP"` ou `"NONE"`.
- `now.title`, `now.artist`, `now.app`: strings ASCII/UTF-8 (vazias quando indisponíveis — nunca inventadas).
- `apps`: até 10 aplicativos com sessões de áudio ativas no Windows.

### `macros`
Envia até 4 páginas com até 6 macros autorizadas por página (lidas de `config/macros.json`, com hot-reload automático):

```json
{
  "v": 1,
  "t": "macros",
  "pages": [
    {"name": "QUICK", "items": [{"id": "mic_mute", "lbl": "MIC MUTE"}, {"id": "lock_pc", "lbl": "LOCK PC"}]}
  ]
}
```

### `macro_ack`
Confirmação imediata de execução de macro:

```json
{"v":1,"t":"macro_ack","id":"mic_mute","ok":true,"msg":"MIC:MUTED"}
```

### `hid_key`
Solicita ao Cardputer o envio de um atalho de teclado HID de hardware (USB HID ou BLE HID), usado por macros de atalho quando a injeção por software do SO é bloqueada por UIPI/Wayland:

```json
{"v":1,"t":"hid_key","mod":8,"key":15}
```

### `disp_ack`
Confirmação de comando do **CardDeck Remote Display** enviado pelo Cardputer (`Fn+O/H/P/I/R`):

```json
{"v":1,"t":"disp_ack","msg":"DISP:FOLLOW","amber":false}
```

### `sys`
Telemetria real do sistema operacional enviada a cada `2 s` (`-1` indica sensor indisponível → exibido como `N/A`):

```json
{
  "v": 1,
  "t": "sys",
  "cpu": 18,
  "gpu": 12,
  "ram": 47,
  "ram_u": 15.1,
  "ram_t": 32.0,
  "ctemp": -1,
  "gtemp": 46,
  "rx": 124,
  "tx": 18,
  "disk_f": 214,
  "disk_p": 58,
  "up": 18420,
  "top": [{"n": "firefox", "c": 8, "m": 1420}]
}
```

## Mensagens: CardDeck → Companion

### `hello`
```json
{"v":1,"t":"hello","fw":"0.5.0","board":"M5Cardputer","mode":"MEDIA"}
```

### `mode`
Notifica o companion sempre que o usuário alterna a tela ativa no Cardputer (`1..5`), alimentando o modo `FOLLOW` do Remote Display:

```json
{"v":1,"t":"mode","mode":"MIXER"}
```

### `disp_cmd`
Comandos do Cardputer para controlar o **CardDeck Remote Display** (sem tocar no tablet):

```json
{"v":1,"t":"disp_cmd","cmd":"toggle_view"}
```

Valores válidos de `cmd`:
- `"toggle_view"` (`Fn+O`): alterna entre `OVERVIEW` e `FOLLOW`.
- `"overview"` (`Fn+H`): retorna imediatamente para `OVERVIEW`.
- `"toggle_blackout"` (`Fn+P`): liga/desliga a tela preta de descanso por software.
- `"toggle_details"` (`Fn+I`): alterna exibição de detalhes extras (processos/macros) no dashboard.
- `"refresh"` (`Fn+R`): força atualização imediata no cliente web do Remote Display.

### `pong`
```json
{"v":1,"t":"pong"}
```

### `master_vol`
```json
{"v":1,"t":"master_vol","delta":4}
```

### `master_mute`
```json
{"v":1,"t":"master_mute"}
```

### `app_vol`
```json
{"v":1,"t":"app_vol","id":"firefox.exe","delta":-5}
```

### `app_mute`
```json
{"v":1,"t":"app_mute","id":"firefox.exe"}
```

### `app_pin`
```json
{"v":1,"t":"app_pin","id":"firefox.exe"}
```

### `macro_run`
Solicita a execução de uma macro **previamente autorizada** pelo seu `id` cadastrado em `config/macros.json`:

```json
{"v":1,"t":"macro_run","id":"mic_mute"}
```

### `refresh`
```json
{"v":1,"t":"refresh"}
```

## Segurança

- O protocolo **não aceita comandos arbitrários de shell ou sistema operacional**.
- Todas as mensagens são validadas por esquema (`v`, `t` e tipos de argumentos) antes de qualquer ação no Windows.
