# Política de Segurança — CardDeck

O **CardDeck** foi projetado para operar **exclusivamente em redes locais confiáveis (LAN)**, sem nuvem, sem telemetria externa e sem exposição à internet.

## Modelo de Segurança Atual

- **Restrição estrita à rede local:** o servidor HTTP (`:47321`), a descoberta UDP (`:47322`), o Mouse Bridge (`:47323`) e o Pocket Remote (`:47324`) rejeitam conexões fora de loopback, RFC1918 ou link-local.
- **Autenticação por dispositivo:**
  - Dispositivos Pocket e novos clientes recebem tokens individuais de 192 bits armazenados apenas como hash SHA-256 em `config/devices.local.json` (ignorado no Git), trocados por cookies `HttpOnly` individuais.
  - O token legado do Genesis Studio (`config/remote_token.local.json`) continua suportado para compatibilidade com o tablet Android 4.2.2.
- **Pareamento e administração locais:** geração de PINs de 6 dígitos (uso único, expiração de 180 s, limite contra força bruta), alteração de permissões e revogação funcionam exclusivamente via `127.0.0.1` (loopback).
- **Permissão explícita para controle remoto:** o controle de mouse/teclado do PC (`Pocket Remote`) exige que `remote_input` seja autorizado explicitamente para aquele dispositivo e pode ser desativado globalmente em `config/pocket_remote.json`.
- **Proteção contra CSRF e execução arbitrária:** `POST /api/cmd` exige header customizado (`X-CardDeck-Requested-With: CardDeckUI`), verificação de `Origin`/`Referer`, rate limit por IP, lista branca fechada de ações e confirmação validada no servidor para macros sensíveis.
- **Privacidade do teclado remoto:** o conteúdo enviado via teclado remoto nunca é salvo em disco nem registrado em logs.

## Limitações e Riscos Residuais Conhecidos

- **HTTP/TCP sem TLS na LAN:** o Android `4.2.2` (WebKit 534 / OpenSSL 1.0.1) não suporta pilhas TLS modernas sem alertas bloqueantes. Por isso, a comunicação trafega em claro dentro da rede Wi-Fi doméstica. **Nunca** encaminhe as portas `47321–47324` no roteador nem exponha o Companion à internet ou a redes públicas/compartilhadas.
- **Execução na sessão do usuário:** o Companion não deve ser executado permanentemente como Administrador/`root`.

## Como Reportar Vulnerabilidades

Se você encontrar uma falha de segurança (por exemplo, bypass de autenticação, CSRF, injeção de comandos ou vazamento de credenciais):
1. **Não** abra uma Issue pública descrevendo passos de exploração antes de uma correção.
2. Utilize a aba **Security → Advisories** do repositório no GitHub (ou entre em contato diretamente pelo perfil `@lulinucs`) descrevendo o cenário, o impacto e os passos para reprodução.
