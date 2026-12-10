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
- **Relógio + Modo Auto:** o botão ▶ alterna sozinho entre as telas escolhidas nas Preferências, cada uma pelo tempo definido; o botão vai enchendo até mudar de tela.

## Como personalizar botões

No menu bar, **Editar botões…** abre o editor na página de Preferências do Mac (`http://127.0.0.1:8765/settings#botoes`, só no próprio Mac). Lá dá para:

- adicionar, editar, remover e mudar a ordem dos botões (até 24);
- escolher o que cada botão abre: **App do Mac** (com a lista das apps instaladas), **Site** (`http://` ou `https://`) ou **Terminal** (um comando);
- juntar **alternativas**: o Mac tenta a primeira e, se não existir, passa à seguinte;
- escolher a aparência: o **ícone da app** (extraído do Mac para a pasta `icons/` ao lado do `buttons.json`) ou **letras e cor**.

O editor grava só a chave `buttons` do `buttons.json` (guarda antes uma cópia em `buttons.json.bak`). O tablet volta a pedir os botões sozinho poucos segundos depois, sem recarregar a página.

O resto (`pages`, `quick_actions`, `outlook_allowed_ips`, `title`) continua no ficheiro: menu **Abrir ficheiro de configuração…**.

### Ordem das telas (`pages`)

A chave opcional `"pages"` define a ordem das telas (abas do topo, deslize e Modo Auto). Para esconder uma tela, basta removê-la da lista:

```json
"pages": ["deck", "outlook", "monitor", "weather", "clock"]
```

IDs válidos: `deck` (Atalhos), `outlook` (Agenda), `monitor` (Monitor), `weather` (Clima) e `clock` (Relógio/Pomodoro). IDs inválidos e repetidos são ignorados; se a chave faltar ou a lista ficar vazia, vale a ordem padrão acima. Se o Relógio estiver escondido, o Pomodoro continua rodando em segundo plano, mas não troca de tela ao terminar uma fase.

O player de música não é uma tela: abre-se a partir do rodapé (toque na capa, no nome ou na seta ⌃; em ecrã estreito, no botão com a nota) e sobe por cima da tela atual. Um `media` antigo na lista é ignorado.

No app instalado, o ficheiro abre pelo menu **Abrir ficheiro de configuração…** (fica em `~/Library/Application Support/MacTabletDeck/buttons.json`). Os botões do tablet atualizam-se sozinhos; para `pages`, recarregue a página do tablet.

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
- **Abrir no navegador**, **Editar botões…** (editor visual) e **Abrir ficheiro de configuração…** (o `buttons.json`).
- **Abrir no tablet (USB)** e **Reabrir no tablet quando o IP mudar** (ver abaixo).
- **Parar/Iniciar servidor**, **Reiniciar servidor** e **Sair**.

> Atenção: o app usa a mesma porta do `./start.sh` (8765 por padrão). Rode apenas um dos dois por vez.

### Abrir a página no tablet pelo cabo (adb)

Se o IP do Mac mudar (por exemplo depois de reiniciar o router), o tablet perde a ligação. Com o tablet ligado por USB, o app abre lá a página com o endereço novo, usando o `adb`:

```zsh
adb shell am start -a android.intent.action.VIEW -d "http://<ip-do-mac>:8765"
```

- Precisa do `adb` no Mac (`brew install android-platform-tools`) e da **Depuração USB** ativa no tablet (Definições › Opções do programador). Na primeira vez, aceite no tablet o pedido para permitir este Mac.
- **Abrir no tablet (USB)** envia o endereço atual na hora.
- **Reabrir no tablet quando o IP mudar** (ligado por padrão): a cada 10 s o app compara o endereço do Mac com o último enviado; se mudou e há um tablet ligado, abre-o lá sozinho. O último endereço fica em `tablet.json`, ao lado do `buttons.json`.
- O browser do tablet reutiliza o mesmo separador, em vez de abrir um novo de cada vez.

### A página reencontra o Mac sozinha (Wi-Fi)

Se a página do tablet estiver aberta quando o IP do Mac muda, ela própria resolve: após 3 pedidos falhados seguidos mostra "Sem ligação ao Mac — a procurar na rede…" e testa os outros endereços da mesma rede (por exemplo `192.168.1.1` a `.254`, na mesma porta), pedindo o favicon do deck. Ao encontrá-lo, muda para o novo endereço e leva o Pomodoro e o modo brilho baixo. Se não encontrar, tenta de novo a cada 30 s. Só funciona enquanto a página continua aberta: se o tablet a recarregar com o Mac fora do ar, use o cabo (acima) ou o IP fixo (abaixo).

Para o IP não mudar, reserve um endereço fixo para o Mac no router (reserva DHCP).

## Alertas do Outlook

O novo Outlook para Mac não pode ser automatizado e a Microsoft Graph pode estar bloqueada pela sua organização. Por isso o Deck lê a **base de notificações do macOS** (`~/Library/Group Containers/group.com.apple.usernoted/db2/db`) e mostra o que o Outlook notificou:

- Página **Agenda** (ícone de calendário no topo, com contador de e-mails não vistos): duas colunas com a agenda de **hoje** e de **amanhã** (ver abaixo) e, em baixo, uma faixa com os 2 últimos e-mails. As notificações de reunião do Outlook já não aparecem na lista (a agenda cobre-as); os banners continuam.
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

## Agenda (calendários publicados)

A página **Agenda** (id interno `outlook`, o ícone do calendário mantém o contador de e-mails novos) mostra duas colunas com rolagem própria: **Hoje** (~55%, com "A decorrer"/"Em N min" e rolagem automática para a reunião atual) e **Amanhã · Sex 04 Dez** (~45%, lista simples), juntando até **6 calendários** (por exemplo Outlook do trabalho + Google pessoal; a legenda de cores aparece uma vez no topo). Em baixo fica uma faixa **Últimos e-mails** com só os **2 alertas de e-mail mais recentes**: o **assunto** em destaque e, à direita, "remetente · hora" (ponto azul nos não vistos; tocar abre o Outlook no Mac). A faixa também mostra o estado do Outlook e esconde-se se não houver e-mails. Tocar num evento abre no Mac a app do seu calendário (Outlook, ou o Google Calendar no browser). Em ecrãs estreitos (≤780 px) as secções ficam empilhadas: Hoje, Amanhã, e-mails. `/api/calendar` devolve também `tomorrow` e `tomorrow_date`. O ecrã do relógio mostra a próxima reunião com a cor do calendário. Os dados vêm de calendários ICS publicados (não precisa de permissões da organização além de poder publicar o calendário).

**Outlook:** na web, **Definições › Calendário › Calendários partilhados › Publicar um calendário**; escolha o calendário e o nível de detalhe ("Todos os detalhes" para ver títulos), clique em **Publicar** e copie o link **ICS** (termina em `.ics`, não o link HTML).

**Google:** em calendar.google.com, **Definições › escolha o calendário › Integrar calendário › "Endereço secreto no formato iCal"** e copie o link.

Depois abra **Preferências…** no menu da barra de menus, secção **Agenda › Adicionar calendário**: nome, cor (azul, verde, laranja, rosa, roxo, vermelho) e o link. O Mac testa o link e diz quantos eventos encontrou. Cada calendário pode ser editado (nome, cor, novo link) ou removido.

Na página:

- A barra à esquerda de cada evento tem a **cor do calendário**; o estado vê-se pelo fundo e pela etiqueta: **A decorrer** (fundo âmbar), **Em N min** (fundo azul, o próximo), passados esmaecidos, provisórios com contorno tracejado. Com mais de um calendário aparece uma legenda (cor + nome).
- As duas colunas têm scroll vertical (toque). Ao abrir a página, e sempre que a lista é atualizada sem lhe tocar nos últimos 60 s, a lista posiciona-se no evento a decorrer (ou no próximo), com o anterior visível por cima. Um gesto vertical dentro de uma lista faz scroll e não muda de página.
- Se o mesmo evento (mesmo UID e início) estiver em dois calendários, aparece uma vez (ganha o primeiro da lista).

Notas:

- **Os links dão acesso de leitura aos calendários: nunca os grave no repositório nem os partilhe.** Só vivem em `settings.json` (já no `.gitignore`, modo 600); as APIs só devolvem o nome, a cor e o host, nunca o link.
- O Mac descarrega cada ICS de 5 em 5 minutos, de forma independente (mantém o último resultado bom de cada calendário se falhar) e envia ao tablet só os eventos de hoje (hora, título, local curto, estado, cor/nome do calendário e se tem ligação Teams). Respeita `outlook_allowed_ips`.
- Eventos cancelados são ignorados; recorrências, exceções e fusos horários (Windows e IANA, como os do Google) são tratados pelas bibliotecas `icalendar` e `recurring-ical-events`. Eventos "livre/transparente" ficam esmaecidos e não contam como "próxima".
- **Entrar** abre a ligação Teams da reunião no Mac (só `https://teams.microsoft.com/` ou `msteams:`).
- Sem calendários, a agenda fica desligada e a página mostra uma dica.
- Migração: o antigo `ics_url` passa para `calendars` como "Trabalho" (azul) na primeira execução. Instalações mais antigas com `calendar.json` também são migradas (o ficheiro não é alterado). `DECK_CALENDAR_FILE` só serve de origem dessa migração.

## Preferências

Menu da barra de menus › **Preferências…** abre `http://127.0.0.1:<porta>/settings` no navegador do Mac, com:

- **Agenda**: lista de calendários (cor, nome, host; nunca o link) com editar/remover e formulário para adicionar (máx. 6). O link é testado antes de guardar.
- **Previsão do tempo**: pesquisa de cidade (Open-Meteo) e guarda nome + coordenadas.
- **Fuso horário**: lista de fusos, com botão "Usar o do Mac".
- **Modo Auto (botão ▶ no tablet)**: que telas entram na rotação e quantos segundos fica em cada uma (3 a 600). A rotação segue a ordem das abas (`pages`). Sem nada guardado, valem todas as telas a 7 s. Ao ligar o ▶, o tablet fica na tela atual se ela estiver na rotação; senão salta logo para a seguinte. O botão passa a pausa e vai enchendo até mudar de tela. Tocar numa aba ou deslizar desliga-o. O tablet recebe as mudanças sozinho, sem recarregar.

Ficam em `settings.json`, ao lado do `buttons.json` (em `~/Library/Application Support/MacTabletDeck/` no app), com permissões 600 e escrita atómica. Na primeira execução migra o link de `calendar.json`, o local de `weather` do `buttons.json` (que passa a ser só o valor inicial) e o fuso do Mac. `DECK_SETTINGS_FILE` muda o caminho (testes).

Acesso só no próprio Mac: `/settings` e `/api/settings*` devolvem 403 a qualquer IP que não seja 127.0.0.1/::1, e os POST exigem o cabeçalho `X-Deck-Settings: 1` e, se houver `Origin`, que seja o próprio servidor (proteção CSRF). Depois de guardar, recarregue a página no tablet.

### Hora do tablet

O tablet (sem NTP) não usa o seu relógio: pede `/api/time` (hora do Mac + fuso configurado) ao abrir e de minuto a minuto, e usa isso no relógio, datas, previsão (Hoje/Amanhã), agenda e alertas do Outlook. Só as durações do Pomodoro usam o relógio local do tablet.
