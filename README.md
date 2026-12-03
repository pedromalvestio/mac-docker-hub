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

### Ordem das telas (`pages`)

A chave opcional `"pages"` define a ordem das telas (abas do topo, deslize e Modo Auto). Para esconder uma tela, basta removê-la da lista:

```json
"pages": ["deck", "media", "monitor", "weather", "clock"]
```

IDs válidos: `deck` (Atalhos), `media` (Mídia), `monitor` (Monitor), `weather` (Clima) e `clock` (Relógio/Pomodoro). IDs inválidos e repetidos são ignorados; se a chave faltar ou a lista ficar vazia, vale a ordem padrão acima. Se o Relógio estiver escondido, o Pomodoro continua rodando em segundo plano, mas não troca de tela ao terminar uma fase.

No app instalado, o arquivo é editado pelo menu **Editar botões…** (fica em `~/Library/Application Support/MacTabletDeck/buttons.json`); basta recarregar a página do tablet.

## Instalar como app

```zsh
./build_app.sh
```

O script gera `dist/Mac Tablet Deck.app` (PyInstaller), assina ad-hoc e instala em `~/Applications`. Abra pelo Spotlight ("Mac Tablet Deck") ou com `open ~/Applications/"Mac Tablet Deck.app"`.

- Na primeira vez o macOS pode pedir permissão de Automação (Spotify, Música, Chrome, Terminal); aceite.
- Se o ícone não aparecer na barra de menus, ative "Mac Tablet Deck" em Ajustes do Sistema › Barra de Menus.
- Rode apenas uma instância por vez: o app e `./start.sh` usam a mesma porta (8765).
- No app empacotado, o `buttons.json` fica em `~/Library/Application Support/MacTabletDeck/`.

## App na barra de menus (beta)

Em vez do Terminal, você pode rodar o Mac Tablet Deck como um app na barra de menus do macOS:

```zsh
./run_menubar.sh
```

Na primeira execução o script cria o `.venv` e instala as dependências (`rumps`). O app não aparece no Dock; só o ícone na barra de menus.

O menu mostra:

- **Status** do servidor (ativo/parado/erro) e a porta.
- **Endereço da rede local** (clique para copiar e digitar no tablet).
- **Métricas** de CPU, temperatura e RAM, atualizadas a cada 3 s.
- **Abrir no navegador**, **Editar botões…** (abre o `buttons.json`).
- **Parar/Iniciar servidor**, **Reiniciar servidor** e **Sair**.

> Atenção: o app usa a mesma porta do `./start.sh` (8765 por padrão). Rode apenas um dos dois por vez.
