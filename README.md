# Mac Tablet Deck (`SM-T110` · Android 4.2.2)

Painel estilo Stream Deck + Smart Dashboard criado especificamente para rodar liso no **Samsung Galaxy Tab 3 Lite (`SM-T110`, 1024×600, Android 4.2.2)** conectado ao **macOS**.

## Como iniciar no Mac

1. Abra o **Terminal** no Mac e execute:
   ```zsh
   cd /Users/pedrosilva/Documents/Development/mac-tablet-deck
   ./start.sh
   ```
2. O Terminal mostrará o endereço local do seu Mac, por exemplo:
   `No Galaxy SM-T110: http://192.168.1.XX:8765`
3. No **Galaxy Tab 3 Lite** (conectado no mesmo Wi-Fi que o Mac), abra o navegador e digite esse endereço.
4. *(Dica)* Para usar sem barras do navegador, adicione a página aos favoritos / tela inicial do navegador.

## O que está incluído

- **Deck de Atalhos (4×3):** `VS Code`, `Claude`, `Copilot`, `Antigravity`, `Antigravity IDE`, `Codex`, `OpenCode`, `Freebuff`, `Chrome`, `Teams`, `Outlook`, `WhatsApp`.
- **Controles rápidos:** `Vol -`, `Mute`, `Vol +`, `Play / Pause`, `Terminal`.
- **Monitor do Mac em tempo real:** CPU (%), Temperatura do chip Apple Silicon (°C média/máx, SSD e Bateria via `IOKit` sem precisar de `sudo`), RAM e Disco.
- **Clima em Linda-a-Velha, Oeiras, Portugal:** buscado pelo Mac (evitando erros de HTTPS no Android 4.2.2) via Open-Meteo.
- **Relógio + Modo Auto:** alterna automaticamente entre as abas estilo Echo Show.

## Como personalizar botões

Edite o arquivo `buttons.json` (basta atualizar o navegador do tablet para ver as alterações).
