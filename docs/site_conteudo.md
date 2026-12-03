# Conteúdo do site do Abaddon (fonte única de texto)

Site estático de quatro páginas, em português do Brasil. Todo texto visível vem daqui, **sem inventar nem resumir** as seções legais. Os links da tabela abaixo aparecem no HTML exatamente como estão aqui.

## Dados fixos

| Item | Valor |
| :-- | :-- |
| Nome do bot | `Abaddon` |
| Link "Adicionar ao servidor" | `https://discord.com/oauth2/authorize?client_id=1577517231590473868&scope=bot+applications.commands&permissions=207872` |
| Link do servidor de suporte | `https://discord.gg/nUdHQbaeDv` |
| Última atualização dos documentos | 2 de dezembro de 2026 |
| Hospedagem do bot | Discloud |
| Ícone do bot (avatar do Discord) | `assets/abaddon-512.jpg`, `assets/abaddon-128.jpg`, `assets/favicon.png`, `assets/apple-touch-icon.png` (já estão na pasta) |

As permissões do convite (`permissions=207872`) são: Ver Canal, Enviar Mensagens, Gerenciar Mensagens, Ler Histórico de Mensagens e Mencionar @everyone.

## Navegação (igual nas quatro páginas)

- Marca: `Abaddon` (leva a `index.html`)
- Links: `Início` (`index.html`), `Comandos` (`comandos.html`), `Termos de Serviço` (`termos.html`), `Privacidade` (`privacidade.html`), `Suporte` (link do servidor de suporte)
- Botão: `Adicionar ao servidor` (link de convite)
- No celular (até 960px), os links ficam atrás de um botão de menu de hambúrguer, sem texto visível; rótulo acessível: `Abrir menu de navegação`. Feito só com HTML e CSS (sem JavaScript).

Rodapé (igual nas quatro páginas): `Abaddon · bot de Discord para RPG de mesa` · `Comandos` · `Termos de Serviço` · `Política de Privacidade` · `Suporte`. Linha final: `Abaddon não é afiliado ao Discord. Discord é marca da Discord Inc.`

## Página 1 — `index.html`

**`<title>`:** `Abaddon · ordem de jogada e dados para RPG no Discord`
**Descrição (meta):** `Bot de Discord para mesas de RPG: rolagem de dados direto no chat e painel de ordem de jogada com botões.`

**Chamada principal**

- Título: `Abaddon`
- Frase: `Ordem de jogada e dados para a sua mesa de RPG, direto no chat do Discord.`
- Botão principal: `Adicionar ao servidor`
- Link secundário: `Servidor de suporte`

**Demonstração: uma conversa do Discord** (é a cara do bot). Em vez de um bloco de terminal, a página mostra um trecho de chat **no visual do Discord** (tema escuro), montado em HTML e CSS, como se fosse um print de uma mesa jogando. Não é imagem: é marcação, com `aria-label="Exemplo de conversa no Discord com o Abaddon"`.

Canal: `# mesa-de-sexta`

Mensagens, nesta ordem (horários só ilustrativos):

1. **Ethan** (avatar com a inicial `E`) — `Hoje às 21:04`
   `2d20kh1+5 ataque`
2. **Abaddon** com o selo `APP` (avatar: `assets/abaddon-128.jpg`) — `Hoje às 21:04`, em **resposta** à mensagem do Ethan (a linha de resposta acima mostra `@Ethan 2d20kh1+5 ataque`)
   `'ataque', ` 23 ` ⟵ [18, ~~7~~] 2d20kh1 + 5`
   (o ` 23 ` em código embutido, como o Discord mostra crases; o `7` riscado)
3. **Olivia** (avatar com a inicial `O`) — `Hoje às 21:05`
   `1d20+3`
4. **Abaddon** `APP` — `Hoje às 21:05`, em resposta à Olivia (`@Olivia 1d20+3`)
   `` ` 17 ` ⟵ [14] 1d20 + 3``
5. **Abaddon** `APP` — `Hoje às 21:06`: o painel da ordem de jogada, exatamente assim:
   - título (o Discord mostra como cabeçalho em negrito): `ORDEM DE JOGADA  |   RODADA #02  |  👉 PRÓXIMO A ROLAR: @Ethan` (com `PRÓXIMO A ROLAR:` sublinhado e `@Ethan` como menção)
   - bloco de código (preservar os espaços):
     ```text
     -> Ethan                      [15]     |   (MACHUCADO)
        Lobo                       [12]     |
        Olivia                     [09]     |
        Noah                       [04]     |   (ESCONDIDO)
     ```
   - linha em itálico: `[] dados         //      () estado atual`
   - título menor: `🔍  PONTOS DE INTERESSE:`
   - bloco de código:
     ```text
     -  Porta trancada
     -  Alavanca na parede
     ```
   - duas fileiras de botões cinza, só com emoji, como no bot: primeira `⏪ ▶️ ⏩`; segunda `👤 🩸 🔎 ➕ ❌`. São decorativos (não clicáveis, fora da ordem de tabulação).

**O que o Abaddon faz** (quatro itens, cada um com título e uma frase):

1. `Dados no chat` — `Digite 1d20+5, 4d6kh3 ou 3d10>=7 direto na conversa. A sintaxe é a mesma do Rollem.`
2. `Ordem de jogada` — `/ordem abre a coleta; cada jogador entra ao rolar a iniciativa e o painel se organiza sozinho.`
3. `Painel com botões` — `Passar e voltar turno, adicionar NPC com rolagem secreta, marcar estados e pontos de interesse.`
4. `Mesa por chat` — `Cada chat pode ter seu mestre e cada jogador escolhe o personagem principal daquela mesa.`

**Como começar** (lista numerada):

1. `Adicione o Abaddon ao seu servidor.`
2. `Cada jogador usa /vincular nome para registrar o personagem.`
3. `O mestre usa /ordem e todos rolam a iniciativa no chat.`
4. `O mestre aperta ▶️ e a rodada começa.`

**Link logo abaixo da lista "Como começar":** `Ver o guia de comandos` (leva a `comandos.html`)

**Aviso curto antes do rodapé:** `Ao adicionar ou usar o Abaddon você concorda com os Termos de Serviço e com a Política de Privacidade.` (com os dois links)

## Página 2 — `termos.html`

**`<title>`:** `Termos de Serviço · Abaddon`
**Título da página:** `Termos de Serviço`
**Linha abaixo do título:** `Última atualização: 2 de dezembro de 2026`

### 1. Aceitação
Ao adicionar o Abaddon a um servidor ou usar qualquer comando ou função dele, você concorda com estes Termos de Serviço e com a Política de Privacidade. Se não concordar, não use o bot e remova-o do seu servidor.

### 2. O que é o Abaddon
O Abaddon é um bot de Discord para sessões de RPG de mesa. Ele rola dados a partir de mensagens do chat e de comandos, guarda os personagens que os jogadores vinculam e mantém um painel de ordem de jogada em cada chat.

### 3. Quem pode usar
Para usar o Abaddon você precisa ter uma conta no Discord e cumprir os Termos de Serviço e as Diretrizes da Comunidade do Discord, inclusive a idade mínima exigida pelo Discord no seu país. Quem adiciona o Abaddon a um servidor é responsável por ter permissão para isso naquele servidor.

### 4. Uso aceitável
Você concorda em não:

- usar o Abaddon para assediar, ameaçar ou prejudicar outras pessoas, nem para publicar conteúdo ilegal;
- tentar derrubar, sobrecarregar ou explorar falhas do bot, por exemplo com envio automatizado de comandos em massa;
- tentar obter dados de outros usuários por meio do bot;
- usar o Abaddon de forma que viole as regras do Discord ou a lei.

O acesso ao bot pode ser limitado ou bloqueado para usuários ou servidores que descumprirem estes termos.

### 5. Conteúdo que você fornece
Nomes de personagens, nomes de mesas, estados e pontos de interesse são escritos por você e continuam sendo seus. Ao enviá-los, você autoriza o Abaddon a guardá-los e exibi-los no servidor em que foram criados, apenas para o funcionamento do bot. Você é responsável pelo conteúdo que envia.

### 6. Disponibilidade
O Abaddon é oferecido gratuitamente, no estado em que se encontra, sem garantia de funcionamento contínuo. O bot pode ficar fora do ar, perder dados em caso de falha ou ter funções alteradas ou removidas a qualquer momento, sem aviso prévio.

### 7. Resultados dos dados
As rolagens usam o gerador de números aleatórios do sistema operacional. O Abaddon é uma ferramenta de entretenimento e não deve ser usado para apostas, sorteios com valor financeiro ou qualquer decisão com consequência real.

### 8. Limitação de responsabilidade
Na medida permitida pela lei, os responsáveis pelo Abaddon não respondem por danos indiretos, perda de dados ou qualquer prejuízo decorrente do uso ou da impossibilidade de uso do bot.

### 9. Encerramento
Você pode parar de usar o Abaddon a qualquer momento removendo o bot do servidor. Para pedir a exclusão dos seus dados, veja a Política de Privacidade.

### 10. Alterações
Estes termos podem ser atualizados. A data no topo indica a versão em vigor, e continuar usando o Abaddon depois de uma alteração significa que você aceita a nova versão.

### 11. Contato
Dúvidas sobre estes termos: fale com a gente no servidor de suporte. (link do servidor de suporte no texto `servidor de suporte`)

## Página 3 — `privacidade.html`

**`<title>`:** `Política de Privacidade · Abaddon`
**Título da página:** `Política de Privacidade`
**Linha abaixo do título:** `Última atualização: 2 de dezembro de 2026`

### 1. Resumo
O Abaddon guarda só o necessário para a ordem de jogada e os personagens funcionarem. Ele não guarda o texto das suas mensagens, não vende dados e não usa dados para publicidade.

### 2. Dados que o Abaddon guarda

- **Identificadores do Discord:** o ID da sua conta, o ID do servidor e o ID do chat em que você usa o bot, além do ID da mensagem do painel de ordem de jogada.
- **Personagens:** os nomes que você registra com `/vincular` e qual deles é o seu principal em cada chat.
- **Mesas:** o nome da mesa e quem é o mestre de cada chat, quando alguém usa `/mestre`.
- **Ordem de jogada em andamento:** os nomes dos participantes, as iniciativas, os estados e os pontos de interesse escritos pelo mestre e pelos jogadores, a rodada e de quem é a vez.

O Abaddon não guarda nome de usuário, apelido, avatar, e-mail, endereço IP nem qualquer dado de pagamento.

### 3. Conteúdo das mensagens
Para rolar dados sem comando, o Abaddon lê as mensagens dos chats em que está presente e verifica se o texto é uma rolagem, como `1d20+5`. Enquanto há uma ordem de jogada aberta no chat, ele também conta a quantidade de mensagens e de caracteres para decidir quando levar o painel de volta ao fim da conversa. Essa leitura acontece na memória, no momento em que a mensagem chega: **o texto das mensagens não é guardado** nem enviado a terceiros.

### 4. Registros técnicos
O bot gera registros técnicos (logs) com data, IDs de mensagem e de chat, tempos de resposta e mensagens de erro, usados apenas para corrigir problemas. Esses registros não contêm o texto das mensagens e ficam no serviço de hospedagem por tempo limitado.

### 5. Para que os dados são usados
Somente para o funcionamento do bot: mostrar a ordem de jogada, colocar o seu personagem na ordem quando você rola a iniciativa, reconhecer o mestre de cada chat e corrigir falhas. Os dados não são usados para publicidade, perfis de comportamento ou treinamento de inteligência artificial.

### 6. Com quem os dados são compartilhados
Os dados não são vendidos nem cedidos. Eles ficam armazenados no serviço de hospedagem do bot (Discloud) e passam pela plataforma do Discord, que tem a própria política de privacidade. Os nomes de personagens, estados e pontos de interesse aparecem para os membros do chat em que foram criados.

### 7. Por quanto tempo os dados ficam guardados

- **Ordem de jogada:** apagada do banco de dados quando o mestre finaliza a sessão com o botão ❌.
- **Personagens:** ficam guardados até você usar `/desvincular`.
- **Personagem principal e mesa de cada chat:** ficam guardados até serem trocados ou até um pedido de exclusão.

Remover o Abaddon de um servidor não apaga automaticamente os dados daquele servidor; para isso, faça um pedido de exclusão.

### 8. Seus direitos
Você pode ver os seus personagens com `/listar` e apagá-los com `/desvincular`. Também pode pedir, pelo servidor de suporte, uma cópia ou a exclusão de todos os dados ligados à sua conta ou ao seu servidor. Atendemos os pedidos nos termos da Lei Geral de Proteção de Dados (Lei nº 13.709/2018). (link no texto `servidor de suporte`)

### 9. Segurança
O banco de dados fica em ambiente de acesso restrito aos responsáveis pelo bot. Nenhum sistema é totalmente seguro, mas guardar poucos dados é a principal medida de proteção.

### 10. Crianças e adolescentes
O Abaddon é destinado a pessoas que podem usar o Discord de acordo com a idade mínima exigida pela plataforma. Não coletamos conscientemente dados de quem está abaixo dessa idade.

### 11. Este site
Este site é estático: não usa cookies, formulários nem ferramentas de análise ou rastreamento.

### 12. Alterações
Esta política pode ser atualizada. A data no topo indica a versão em vigor.

### 13. Contato
Dúvidas ou pedidos sobre os seus dados: fale com a gente no servidor de suporte. (link no texto `servidor de suporte`)

## Página 4 — `comandos.html`

**`<title>`:** `Guia de comandos · Abaddon`
**Descrição (meta):** `Guia do Abaddon: como rolar dados no chat, os comandos de jogador e de mestre e os botões do painel de ordem de jogada.`
**Título da página:** `Guia de comandos`
**Linha abaixo do título:** `Tudo o que o Abaddon faz: dados no chat, comandos e os botões do painel.`

Mesma estrutura das páginas legais: índice na lateral (no celular, no topo) e seções numeradas com âncora. As tabelas abaixo viram tabelas no HTML. Nomes de comandos, expressões de dados e exemplos de resposta ficam em fonte monoespaçada. Parâmetro entre colchetes é opcional.

### 1. Começando
1. Adicione o Abaddon ao seu servidor.
2. Cada jogador usa `/vincular nome` para registrar o personagem.
3. O mestre usa `/ordem` e todos rolam a iniciativa no chat.
4. O mestre aperta ▶️ e a rodada começa.

### 2. Dados no chat
Mande uma mensagem que comece com uma expressão de dados e o Abaddon responde com o total e cada dado. Não precisa de comando. A sintaxe é a mesma do Rollem.

| Você manda | O que acontece |
| :-- | :-- |
| `1d20+5` | Rola e soma. Vale `+`, `-`, `*`, `/` e parênteses, como `(2d6+4)*2`. |
| `2d20kh1` | Vantagem: rola dois e fica com o maior. `kl1` fica com o menor. |
| `4d6kh3` | Rola quatro e mantém os três maiores. |
| `2#d20` | Repete a rolagem duas vezes, uma linha para cada. |
| `1d6!` | Dado que explode: tirou o máximo, rola mais um. |
| `2d6r1` | Rola de novo os dados que saírem 1. |
| `3d10>=7` | Conta sucessos: quantos dados saíram 7 ou mais. |
| `1d20+5>=15` | Compara o total e diz se foi sucesso ou falha. |
| `1d20 ataque` | O texto depois da expressão vira comentário na resposta. |
| `4dF` e `d%` | Dados Fate e d100. |
| `&2+2` | Faz a conta sem dados. |

- A resposta destaca a mensagem só para quem rolou. Ninguém mais é notificado.
- Máximos e mínimos naturais saem em negrito; dados descartados saem riscados.
- Mensagens que não começam com uma expressão, como `rolo 1d20`, são ignoradas.
- Limites: até 100 dados por termo, 500 dados por mensagem e dados de 2 a 1000 faces. Fora disso o Abaddon responde com ❌ e o motivo.

### 3. Comandos de jogador
As respostas destes comandos aparecem só para quem usou e somem sozinhas depois de alguns segundos.

| Comando | O que faz |
| :-- | :-- |
| `/rolar expressao` | Rola a expressão, com a mesma sintaxe do chat. A resposta é pública. |
| `/vincular nome` | Registra mais um personagem seu neste servidor (até 10). |
| `/desvincular` | Mostra os seus personagens para você escolher qual remover. |
| `/listar` | Lista os seus personagens, com ⭐ no principal deste chat. |
| `/principal` | Escolhe o personagem principal deste chat: com dois ou mais personagens, é com ele que você entra na ordem ao rolar. |
| `/editar` | Muda o nome de um dos seus personagens: escolha qual e corrija o nome. |
| `/sair` | Tira você da ordem de jogada do chat. |

### 4. Comandos do mestre

| Comando | O que faz |
| :-- | :-- |
| `/mestre [mesa] [jogador]` | Registra o mestre fixo deste chat e, com `mesa`, dá nome à mesa. Com `jogador`, passa o posto para outra pessoa. |
| `/ordem [pois]` | Abre a ordem de jogada no chat e chama todos para rolar a iniciativa. `pois` são pontos de interesse separados por vírgula. |
| `/rerolar jogador` | A próxima rolagem desse jogador vira a nova iniciativa dele, mesmo com a rodada em andamento. |
| `/remover personagem` | Tira um personagem ou NPC da ordem. |
| `/posicao personagem nova_posicao` | Move o personagem para a posição escolhida (1 é o primeiro). |
| `/modificar-dados personagem [valor]` | Troca a iniciativa de uma linha e a reposiciona. Sem `valor`, a linha fica `[--]`. |
| `/vincular nome jogador` | Vincula um personagem a outra pessoa. |
| `/desvincular jogador` | Remove um personagem de outra pessoa. |
| `/principal jogador` | Escolhe o personagem principal de outra pessoa neste chat. |
| `/editar jogador` | Muda o nome de um personagem de outra pessoa. |

Mestre de um chat é quem foi registrado com `/mestre`, quem abriu a ordem que está em andamento ou quem tem a permissão Gerenciar Mensagens no canal.

### 5. Botões do painel
O painel da ordem de jogada tem oito botões. Quando o botão dá certo, o resultado aparece direto no painel.

| Botão | Quem usa | O que faz |
| :-- | :-- | :-- |
| ⏪ | Mestre | Volta um turno. |
| ▶️ | Mestre | Ordena por iniciativa e começa a rodada 1. Com a entrada reaberta, fecha a entrada e a rodada segue. |
| ⏩ | Mestre ou o jogador da vez | Passa o turno. A rodada sobe depois do último. |
| 👤 | Mestre | Adiciona um NPC. O Abaddon rola a iniciativa dele em segredo e o coloca na posição certa. |
| 🩸 | Mestre (qualquer linha) ou jogador (a própria) | Escreve o estado atual, como `MACHUCADO`. Vazio limpa. |
| 🔎 | Mestre ou quem está na ordem | Edita os pontos de interesse, um por linha. |
| ➕ | Mestre | Reabre a entrada para quem chegou depois: quem ainda não está na ordem entra ao rolar. |
| ❌ | Mestre | Encerra a sessão. O painel fica no chat como histórico, sem botões. |

### 6. Como funciona a ordem de jogada
1. **Coleta.** O mestre usa `/ordem`. Cada jogador com personagem vinculado rola no chat e entra com o resultado como iniciativa. Rolar de novo troca o valor.
2. **Início.** O mestre aperta ▶️: o painel ordena do maior para o menor e trava as iniciativas. A partir daí, rolar dados não mexe mais no painel.
3. **Rodadas.** ⏩ passa o turno e ⏪ volta. O painel chama quem é a vez e acompanha o fim da conversa.
4. **Quem chegou atrasado.** O mestre aperta ➕, a pessoa rola e entra na posição da iniciativa dela, sem tirar a vez de ninguém. O ▶️ fecha a entrada.
5. **Fim.** O mestre aperta ❌ e o painel fica como histórico.

Quem rola sem personagem vinculado durante a coleta recebe uma dica para usar `/vincular`.

### 7. Bom saber
- Cada servidor tem os próprios dados: personagens são por servidor; mesas, principais e ordens de jogada são por chat.
- Cada jogador ocupa no máximo uma linha da ordem. Para trocar de personagem, o mestre usa `/remover` e o jogador rola de novo.
- Só a abertura da ordem chama todos; depois o Abaddon notifica apenas quem é a vez.
- Ficou com dúvida? Fale com a gente no servidor de suporte. (link no texto `servidor de suporte`)
