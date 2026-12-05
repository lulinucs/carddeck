# Instalação e Primeiros Passos

Este guia cobre a instalação completa do **CardDeck** a partir do código-fonte clonado, sem depender de caminhos específicos de ambiente.

## 1. Requisitos

### CardDeck Companion (PC)
- **Windows 10/11 (validado):** Python `3.10+` (testado em Python `3.12`).
- **Linux — Pop!_OS 24.04 / X11 & PipeWire (validado):** Python `3.10+`, `systemd --user`, PipeWire/PulseAudio (`libpulse.so.0` / `pactl`) e X11 (`libX11.so.6` / `libXtst.so.6` para Pocket Remote e Mouse Bridge).

### Compilação dos APKs Android (opcional — apenas se quiser compilar do zero)
- **JDK 17** (ex.: Eclipse Temurin / OpenJDK 17).
- **Android SDK Command-Line Tools** com:
  - `platforms;android-34`
  - `build-tools;34.0.0`
  - `platform-tools` (`adb`)
- Não é necessário instalar Android Studio nem Gradle.

### Firmware do M5Stack Cardputer (opcional)
- **PlatformIO CLI** (ou extensão PlatformIO) e cabo USB-C de dados.

---

## 2. Instalar e Executar o CardDeck Companion

```powershell
git clone https://github.com/lulinucs/carddeck.git
cd carddeck
```

### Modo rápido (execução direta no terminal)

```powershell
python -m venv companion\.venv
.\companion\.venv\Scripts\pip.exe install -r companion\requirements.txt
.\companion\.venv\Scripts\python.exe -m carddeck_companion --http-port 47321
```

Abra `http://127.0.0.1:47321/` (Studio) ou `http://127.0.0.1:47321/pocket` (Pocket) no navegador do próprio computador para testar imediatamente.

### Instalação permanente em segundo plano (Windows — Agendador de Tarefas)

```powershell
# Instala na sessão do usuário atual (silencioso via pythonw.exe, reinicia após falhas):
.\companion\manage.ps1 install

# Opcional: habilitar Mouse Bridge ou desativar Bluetooth/Cardputer:
.\companion\manage.ps1 install -EnableMouseBridge
.\companion\manage.ps1 install -NoBluetooth
.\companion\manage.ps1 install -NoCardputer

# Operação diária:
.\companion\manage.ps1 status
.\companion\manage.ps1 restart
.\companion\manage.ps1 stop
.\companion\manage.ps1 start
.\companion\manage.ps1 logs -Tail 50
.\companion\manage.ps1 update      # preserva config/
```

### Firewall local (Windows, opcional)

Se o perfil Wi-Fi do Windows estiver como **Rede Privada**, normalmente a LAN já consegue alcançar o Python. Para criar regras restritas explicitamente à sub-rede local (`LocalSubnet`, perfil `Private`), execute em um PowerShell como Administrador:

```powershell
.\companion\manage.ps1 firewall
```

Portas utilizadas exclusivamente na rede local:
- `TCP 47321` — Servidor HTTP (CardDeck Studio `/`, CardDeck Pocket `/pocket` e API `/api/*`)
- `UDP 47322` — Descoberta automática LAN (`CARDDECK_DISCOVER_V1`)
- `TCP 47323` — Mouse Bridge (`PC → Tablet`, opcional)
- `TCP 47324` — Pocket Remote (`Smartphone → PC`, exige permissão por dispositivo)

### Linux (`systemd --user` — validado no Pop!_OS 24.04 X11 + PipeWire)

```bash
# Instalar e iniciar o serviço permanente (com Mouse Bridge opcional via CARDDECK_ARGS):
./companion/linux/manage.sh install
# ou: CARDDECK_ARGS="--enable-mouse-bridge" ./companion/linux/manage.sh install

./companion/linux/manage.sh status
./companion/linux/manage.sh logs

# Liberar portas somente para a rede local no UFW (se ativo):
sudo ufw allow from 192.168.0.0/16 to any port 47321 proto tcp comment 'CardDeck HTTP'
sudo ufw allow from 192.168.0.0/16 to any port 47322 proto udp comment 'CardDeck Discovery'
sudo ufw allow from 192.168.0.0/16 to any port 47323 proto tcp comment 'CardDeck Mouse Bridge'
sudo ufw allow from 192.168.0.0/16 to any port 47324 proto tcp comment 'CardDeck Pocket Remote'

# Parear smartphone (Pocket) e gerenciar dispositivos:
./companion/linux/devices.sh pair --allow-remote --name "Meu Smartphone"
./companion/linux/devices.sh list

# Compilar o APK do Studio no Linux (JDK 17 + Android SDK):
./tablet/android-kiosk/build.sh
```

---

## 3. Configuração Inicial

Os arquivos em `config/` controlam o comportamento do Companion:

- `config/macros.json`: páginas e ações locais autorizadas (apps, URLs, atalhos, scripts). Ações destrutivas (`lock_screen`, `shutdown`, `reboot`, `sleep`) exigem confirmação explícita no servidor.
- `config/mixer_favorites.json`: aplicativos fixados no topo do Audio Mixer.
- `config/mouse_bridge.json`: habilitação (`enabled: false` por padrão), atalhos (`ctrl+alt+g` / `ctrl+alt+escape`), taxa (`max_hz: 30`) e sensibilidade do Mouse Bridge.
- `config/pocket_remote.json`: habilitação global (`enabled: true` — ainda exige autorização individual por smartphone), porta (`47324`) e timeout de heartbeat.

Credenciais e preferências geradas em execução (`config/remote_token.local.json`, `config/devices.local.json`, `config/display_prefs.json`) são criadas localmente e ignoradas pelo Git.

---

## 4. Compilar e Instalar os APKs Android

### Compilar do zero (sem Gradle)

```powershell
# CardDeck Studio (tablet legado — minSdk=17, targetSdk=17):
.\tablet\android-kiosk\build.ps1

# CardDeck Pocket (smartphones — minSdk=21, targetSdk=34):
.\pocket\android-pocket\build.ps1
```

Por padrão, cada script gera automaticamente uma keystore local (ignorada pelo Git) na primeira execução. Para usar uma chave própria, defina antes de compilar:

```powershell
$env:CARDDECK_KEYSTORE = "C:\caminho\para\sua.keystore"
$env:CARDDECK_KEY_ALIAS = "meu-alias"
$env:CARDDECK_KEYSTORE_PASS = "sua-senha"
```

### Instalar no Tablet dedicado (CardDeck Studio)

```powershell
# Diagnóstico somente leitura via ADB:
.\tablet\inspect_tablet.ps1

# Compilar, instalar, provisionar token local via USB e abrir:
.\tablet\provision_tablet.ps1 -Rebuild
```

### Instalar em Smartphone Android (CardDeck Pocket — não-intrusivo)

1. Descubra o serial exato do celular conectado via USB:
   ```powershell
   & "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" devices -l
   ```
2. Instale e provisione selecionando explicitamente o serial (sem alterar launcher, boot ou configurações do aparelho):
   ```powershell
   .\pocket\provision_pocket.ps1 -Serial <SERIAL_ADB> -AllowRemote
   ```

### Pareamento via PIN (sem cabo USB)

Com o APK instalado (ou usando um navegador autorizado na LAN em `http://<IP_DO_PC>:47321/pocket`):

```powershell
# Gera PIN temporário de 6 dígitos (uso único, expira em 180 s):
.\companion\devices.ps1 pair -AllowRemote -Name "Meu Smartphone"

# Gerenciamento posterior:
.\companion\devices.ps1 list
.\companion\devices.ps1 allow-remote -DeviceId <id>
.\companion\devices.ps1 deny-remote -DeviceId <id>
.\companion\devices.ps1 revoke -DeviceId <id>
```

---

## 5. Firmware do M5Stack Cardputer (Opcional)

Antes da primeira gravação, recomenda-se fazer backup completo dos 8 MB da flash original seguindo [BACKUP_RESTORE.md](BACKUP_RESTORE.md).

```powershell
cd firmware
pio run                          # apenas compilar
pio run -t upload                # compilar e gravar via USB
```

---

## 6. Desinstalação

### Companion (Windows)
```powershell
.\companion\manage.ps1 uninstall
```
*(Remove a tarefa agendada e encerra o processo preservando `config/` e os logs caso queira reinstalar depois.)*

### CardDeck Pocket (Smartphone)
Desinstale normalmente pelo Android (como qualquer aplicativo comum) ou via:
```powershell
adb -s <SERIAL_ADB> uninstall com.carddeck.pocket
```

### CardDeck Studio (Tablet)
```powershell
adb -s <SERIAL_TABLET> uninstall com.carddeck.display
```
