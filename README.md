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

## Alertas do Outlook

O novo Outlook para Mac não pode ser automatizado e a Microsoft Graph pode estar bloqueada pela sua organização. Por isso o Deck lê a **base de notificações do macOS** (`~/Library/Group Containers/group.com.apple.usernoted/db2/db`) e mostra o que o Outlook notificou:

- Página **Outlook** (ícone de envelope no topo, com contador de não vistos): reuniões à esquerda, e-mails à direita.
- **Banners** sobre qualquer página quando chega um alerta novo (8 s; toque para abrir a página Outlook, × para fechar).
- Linha `Outlook: N novos` no menu da barra de menus.

Requisitos:

1. Dê **Acesso total ao disco** ao Mac Tablet Deck: Ajustes do Sistema › Privacidade e Segurança › Acesso total ao disco › ative "Mac Tablet Deck" e reabra o app. Sem isso a página mostra o aviso de permissão (use "Diagnóstico Outlook" no menu para testar).
2. As **notificações do Outlook** têm de estar ativas (Ajustes › Notificações › Microsoft Outlook) com banners/alertas e pré-visualização do texto.

Limitações:

- Só aparece o que o Outlook notificou; não há agenda completa nem caixa de entrada.
- A distinção reunião/e-mail é uma heurística pela categoria da notificação (`category` fica guardada em cada alerta).
- O histórico (últimos 50 alertas) fica em `outlook_history.json`, ao lado do `buttons.json`.

Restringir a um aparelho: em `buttons.json` defina `"outlook_allowed_ips": ["192.168.1.50"]`. Se a lista não estiver vazia, os outros IPs recebem 403 ("Este aparelho não está autorizado"); o Mac (127.0.0.1) é sempre permitido. O IP do aparelho aparece na página Outlook quando não autorizado e no campo `client_ip` de `/api/outlook`.

Privacidade: o texto das notificações só é lido localmente, guardado em `outlook_history.json` e enviado apenas para os aparelhos da sua rede que abrirem o Deck (ou os autorizados). O diagnóstico nunca grava o conteúdo das mensagens.

## Agenda (calendário publicado)

A página **Outlook** mostra a agenda de hoje (coluna "Reuniões · Hoje") e o ecrã do relógio mostra a próxima reunião. Os dados vêm de um calendário ICS publicado no Outlook na web (não precisa de permissões da organização além de poder publicar o calendário).

1. No Outlook na web: **Definições › Calendário › Calendários partilhados › Publicar um calendário**. Escolha o calendário e o nível de detalhe ("Todos os detalhes" para ver títulos) e clique em **Publicar**.
2. Copie o link **ICS** (termina em `.ics`, não o link HTML).
3. Abra **Preferências…** no menu da barra de menus, cole o link na secção **Agenda** e clique em **Guardar** (o Mac testa o link e diz quantos eventos encontrou).

Notas:

- **O link dá acesso de leitura ao seu calendário: nunca o grave no repositório nem o partilhe.** Só vive em `settings.json` (já no `.gitignore`, modo 600); não aparece em `/api/config` nem em nenhuma resposta da API.
- O Mac descarrega o ICS de 5 em 5 minutos (mantém o último resultado se falhar) e envia ao tablet só os eventos de hoje (hora, título, local curto, estado e se tem ligação Teams). Respeita `outlook_allowed_ips`.
- Eventos cancelados são ignorados; recorrências, exceções e fusos horários do Windows são tratados pelas bibliotecas `icalendar` e `recurring-ical-events`.
- **Entrar** abre a ligação Teams da reunião no Mac (só `https://teams.microsoft.com/` ou `msteams:`).
- Sem link configurado, a agenda fica desligada e a página Outlook mostra uma dica.
- Instalações antigas: se existir `calendar.json`, o link é migrado para as Preferências na primeira execução (o ficheiro não é alterado). `DECK_CALENDAR_FILE` só serve de origem dessa migração.


## Preferências

Menu da barra de menus › **Preferências…** abre `http://127.0.0.1:<porta>/settings` no navegador do Mac, com:

- **Agenda**: link ICS (mostra só "Configurado ✓ (host)", nunca o link), guardar/remover. O link é testado antes de guardar.
- **Previsão do tempo**: pesquisa de cidade (Open-Meteo) e guarda nome + coordenadas.
- **Fuso horário**: lista de fusos, com botão "Usar o do Mac".

Ficam em `settings.json`, ao lado do `buttons.json` (em `~/Library/Application Support/MacTabletDeck/` no app), com permissões 600 e escrita atómica. Na primeira execução migra o link de `calendar.json`, o local de `weather` do `buttons.json` (que passa a ser só o valor inicial) e o fuso do Mac. `DECK_SETTINGS_FILE` muda o caminho (testes).

Acesso só no próprio Mac: `/settings` e `/api/settings*` devolvem 403 a qualquer IP que não seja 127.0.0.1/::1, e os POST exigem o cabeçalho `X-Deck-Settings: 1` e, se houver `Origin`, que seja o próprio servidor (proteção CSRF). Depois de guardar, recarregue a página no tablet.

### Hora do tablet

O tablet (sem NTP) não usa o seu relógio: pede `/api/time` (hora do Mac + fuso configurado) ao abrir e de minuto a minuto, e usa isso no relógio, datas, previsão (Hoje/Amanhã), agenda e alertas do Outlook. Só as durações do Pomodoro usam o relógio local do tablet.
