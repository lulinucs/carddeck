# Backup e Restauração do Firmware Original

Antes de gravar o firmware do **CardDeck**, foi realizado um backup completo da memória flash de **8 MB** (`0x00000000` até `0x00800000`) do M5Stack Cardputer conectado na porta `COM3`.

## Informações do dispositivo e do backup (exemplo de referência)

- **Chip:** ESP32-S3 (QFN56)
- **Flash:** 8 MB embarcada (quad, 3.3 V)
- **Arquivo local (não versionado no Git):** `backups/cardputer_factory_8mb.bin`
- **Tamanho:** `8.388.608` bytes (`0x800000`)
- **Integridade recomendada:** validar sempre com `esptool.py verify_flash` -> `-- verify OK (digest matched)` e guardar o hash em `backups/cardputer_factory_8mb.sha256`.
- **Conteúdo típico do dump de fábrica:** tabela de partições original do M5Stack Cardputer (`app0` / `M5Launcher` e `app1`).

## Como criar o seu backup antes do primeiro flash

```powershell
$py = "$env:USERPROFILE\.platformio\penv\Scripts\python.exe"
$esp = "$env:USERPROFILE\.platformio\packages\tool-esptoolpy\esptool.py"
New-Item -ItemType Directory -Force -Path .\backups | Out-Null
& $py $esp --chip esp32s3 --port COM3 --baud 921600 read_flash 0x0 0x800000 .\backups\cardputer_factory_8mb.bin
(Get-FileHash .\backups\cardputer_factory_8mb.bin -Algorithm SHA256).Hash | Set-Content .\backups\cardputer_factory_8mb.sha256
```

> Nunca envie dumps completos da flash (`backups/*.bin`) para repositórios públicos: eles podem conter firmware proprietário de fábrica, calibrações e credenciais Wi-Fi/BLE armazenadas na NVS.

## Como restaurar o firmware original

1. Conecte o M5Stack Cardputer via USB.
2. Caso o dispositivo esteja executando USB HID e não entre automaticamente em modo de gravação:
   - Desligue a chave de energia (ou mantenha conectado), **segure o botão `G0` (BTN/BOOT)** no topo do módulo StampS3 e pressione o botão `RST` (ou ligue novamente), depois solte `G0`.
3. Identifique a porta COM (ex.: `COM3`) e execute no PowerShell a partir da raiz do repositório:

```powershell
$py = "$env:USERPROFILE\.platformio\penv\Scripts\python.exe"
$esp = "$env:USERPROFILE\.platformio\packages\tool-esptoolpy\esptool.py"
& $py $esp --chip esp32s3 --port COM3 --baud 921600 write_flash 0x0 .\backups\cardputer_factory_8mb.bin
```

4. Opcionalmente, valide a gravação com:

```powershell
& $py $esp --chip esp32s3 --port COM3 --baud 921600 verify_flash 0x0 .\backups\cardputer_factory_8mb.bin
```

5. Pressione `RST` (ou reconecte o USB) para iniciar o firmware restaurado.
