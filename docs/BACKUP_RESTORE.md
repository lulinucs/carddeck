# Backup e Restauração do Firmware Original

Antes de gravar o firmware do **CardDeck**, foi realizado um backup completo da memória flash de **8 MB** (`0x00000000` até `0x00800000`) do M5Stack Cardputer conectado na porta `COM3`.

## Informações do dispositivo e do backup

- **Chip:** ESP32-S3 (QFN56, rev v0.2)
- **Flash:** 8 MB embarcada (GigaDevice, quad, 3.3 V)
- **MAC:** `c0:4e:30:11:83:18`
- **Arquivo local (não versionado no Git):** `backups/cardputer_factory_8mb.bin`
- **Tamanho:** `8.388.608` bytes (`0x800000`)
- **SHA-256:** `25D84E75070E13F9D353FA6301218C8A5A4E3A73C46419DBBA0D5FD1E501050A`
- **Integridade verificada:** `esptool.py verify_flash` -> `-- verify OK (digest matched)`
- **Conteúdo identificado no dump:** Tabela de partições com `app0` (`M5Launcher` para `m5stack-cardputer`) e `app1`.

## Verificar integridade do arquivo de backup (PowerShell)

```powershell
(Get-FileHash .\backups\cardputer_factory_8mb.bin -Algorithm SHA256).Hash
```

O hash deve corresponder exatamente a:
`25D84E75070E13F9D353FA6301218C8A5A4E3A73C46419DBBA0D5FD1E501050A`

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
