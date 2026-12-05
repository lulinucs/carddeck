# CardDeck Companion Protocol (v1)

Protocolo bidirecional versionado entre o **M5Stack Cardputer (CardDeck)** e o **serviço companion em Python (Windows)**.

## Transporte

- **Canal primário (Fase 3):** USB CDC (`Serial`, 115200 bps, 8N1), coexistindo com USB HID no dispositivo composto (`VID_303A&PID_1001`, interface CDC `MI_01`).
- **Formato:** NDJSON (um objeto JSON compacto em UTF-8 por linha, terminado por `\n`).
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

## Mensagens: CardDeck → Companion

### `hello`
```json
{"v":1,"t":"hello","fw":"0.3.0","board":"M5Cardputer"}
```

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

### `refresh`
```json
{"v":1,"t":"refresh"}
```

## Segurança

- O protocolo **não aceita comandos arbitrários de shell ou sistema operacional**.
- Todas as mensagens são validadas por esquema (`v`, `t` e tipos de argumentos) antes de qualquer ação no Windows.
