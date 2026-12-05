# Solução de Problemas (Troubleshooting)

Coletânea de problemas reais encontrados durante o desenvolvimento e uso diário em hardware antigo e moderno.

## 1. Tablet Genesis descarrega mesmo plugado no cabo USB do PC
- **Causa:** portas USB comuns de computador limitam a corrente em ~`500 mA` (`2,5 W`), enquanto um tablet LCD de 10" com tela acesa e Wi-Fi consome ~`1.100–1.200 mA`. Mesmo mostrando o ícone de carga (`USB powered: true`), a tensão da bateria cai gradualmente.
- **Solução:** ligue o tablet em um **carregador de tomada `5V / 2A`** (`AC powered`). No uso diário o CardDeck Studio e o Mouse Bridge operam 100% via Wi-Fi e não precisam do cabo USB no PC. Se precisar manter na USB temporariamente, baixe o brilho para `10%` no botão de bateria/brilho do topo e use `Sleep` quando não estiver olhando.

## 2. `adb shell` retorna `error: closed` no Android 4.2.2 (Genesis)
- **Causa:** no Android 4.2.2, o primeiro comando `adb shell` logo após o daemon `adb` iniciar pode fechar o socket antes da negociação terminar.
- **Solução:** aguarde ~2 s após `adb start-server` ou repita o comando (os scripts do projeto já incluem espera/retry).

## 3. Smartphone não aparece em `adb devices` ou Windows mostra `Unknown USB Device (Device Descriptor Request Failed)`
- **Causa:** cabo apenas de carga (sem pinos de dados `D+`/`D-`), hub USB com queda de tensão ou celular em modo "Somente carregar".
- **Solução:** conecte diretamente em uma porta USB da placa-mãe com cabo de dados confiável, desbloqueie a tela, troque o modo USB para **Transferência de arquivos (MTP)** e confirme o popup *"Permitir depuração USB?"*. Se a porta USB do celular estiver danificada, você ainda pode parear via Wi-Fi usando PIN de 6 dígitos (`.\companion\devices.ps1 pair -AllowRemote`).

## 4. `POST /api/cmd` retorna `401 UNAUTHORIZED`
- **Causa:** o dispositivo não recebeu token válido ou foi revogado.
- **Solução:**
  - **Studio (Genesis):** reprovisione via `.\tablet\provision_tablet.ps1` (grava o token local e renova o cookie `HttpOnly`).
  - **Pocket (Smartphone):** pareie via `.\companion\devices.ps1 pair -AllowRemote` ou `.\pocket\provision_pocket.ps1 -Serial <SERIAL> -AllowRemote`.

## 5. Pocket Remote mostra "Permissão explícita necessária" (`ERR FORBIDDEN_REMOTE`)
- **Causa:** por segurança, novos dispositivos não recebem permissão de mouse/teclado automaticamente a menos que `-AllowRemote` seja informado no pareamento/provisionamento.
- **Solução:** liste o `DeviceId` e autorize no PC:
  ```powershell
  .\companion\devices.ps1 list
  .\companion\devices.ps1 allow-remote -DeviceId <DEVICE_ID>
  ```

## 6. Mouse Bridge não captura ou retorna erro de atalho já registrado (`err=1409`)
- **Causa:** outro aplicativo do Windows já registrou o atalho global configurado.
- **Solução:** o backend tenta automaticamente fallbacks (`ctrl+alt+g` → `ctrl+alt+space` → `ctrl+alt+f12` → `ctrl+shift+f12`). Verifique qual atalho ficou ativo em `http://127.0.0.1:47321/api/mouse_bridge` ou personalize `toggle_hotkey` em `config/mouse_bridge.json`. Para liberar o cursor a qualquer instante, use **`Ctrl + Alt + Esc`**.

## 7. Tablet ou smartphone não encontra o Companion na rede Wi-Fi
- **Causas comuns:**
  1. PC e celular/tablet estão em redes ou sub-redes diferentes (ex.: rede de visitantes com *AP Isolation*).
  2. Perfil de rede do Windows configurado como **Rede Pública** (bloqueando UDP `47322` e TCP `47321`).
- **Solução:** garanta que ambos estejam no mesmo Wi-Fi sem isolamento de clientes, defina a rede doméstica do Windows como **Privada** e rode `.\companion\manage.ps1 firewall` em um PowerShell elevado.

## 8. Capas de músicas do Spotify não aparecem
- **Causa conhecida já corrigida (`v0.7.0`):** músicas do Spotify chegam pelo Windows SMTC como PNG `640×640` (~`650 KB`), que era descartado antes da transcodificação com `Pillow`.
- **Solução:** confirme que `Pillow` está instalado no virtualenv (`.\companion\.venv\Scripts\pip.exe install -r companion\requirements.txt`) e reinicie o serviço (`.\companion\manage.ps1 restart`).
