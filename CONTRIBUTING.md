# Contribuindo com o CardDeck

O **CardDeck** é um projeto pessoal e experimental voltado para reaproveitamento de hardware e software leve. Contribuições, testes em equipamentos antigos, relatos de bugs e melhorias de documentação são muito bem-vindos.

## Como você pode ajudar

- **Testes em hardware antigo ou diverso:** tablets Android 4.x/5.x/6.x, smartphones encostados na gaveta, diferentes resoluções e versões de WebView.
- **Suporte Linux (Pop!_OS 24.04 / Wayland / X11):** implementação e validação real dos backends de áudio (PipeWire/PulseAudio), mídia (MPRIS2), telemetria (`lm-sensors`/GPU) e entrada remota (`xdg-desktop-portal` / `libei`).
- **Correções de bugs e ergonomia:** melhorias no Studio, no Pocket, no Mouse Bridge ou no firmware do Cardputer.
- **Documentação e guias:** melhorias de clareza, traduções e soluções de problemas reais.

## Princípios para Pull Requests

Antes de abrir um PR, alinhe sua mudança com a filosofia do projeto:
1. **Preserve a compatibilidade com o hardware legado:** alterações no CardDeck Studio (`companion/carddeck_companion/web/index.html`, `style.css`, `app.js`) devem permanecer 100% compatíveis com Android 4.2.2 / WebKit 534 (ES5, sem Flexbox/Grid/CSS variables). Recursos modernos do Pocket ficam isolados em `web/pocket/`.
2. **Mantenha poucas dependências:** evite introduzir frameworks frontend, CDNs externos, Gradle, AndroidX ou bibliotecas pesadas sem justificativa técnica forte.
3. **Respeite a segurança local-first:** sem chamadas à nuvem, sem execução arbitrária de comandos via rede e sem expor credenciais/arquivos locais.
4. **Honestidade nas medições:** não declare compatibilidade com hardware ou SO que não tenha sido testado de fato.

## Rodando os testes localmente

```powershell
.\companion\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Para mudanças nos APKs Android, valide a compilação limpa com:

```powershell
.\tablet\android-kiosk\build.ps1
.\pocket\android-pocket\build.ps1
```
