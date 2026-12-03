# Abaddon

Bot de Discord para sessões de RPG de mesa: rolagem de dados no chat (sintaxe do [Rollem](https://rollem.rocks/docs/syntax)), vários personagens por jogador e um painel de **ordem de jogada** em texto puro, com botões, que se reposiciona sozinho no fim do chat (*sticky tracker*). A ordem nasce de uma **coleta de iniciativas**: cada jogador rola no chat e entra no painel; o mestre aperta ▶️ e a rodada começa com as iniciativas travadas.

Python 3.11 ou mais novo (desenvolvido e testado no 3.14) · discord.py 2.7 · aiosqlite · Pydantic v2.

**Site:** [abaddon.discloud.dev](https://abaddon.discloud.dev/) · [Guia de comandos](https://abaddon.discloud.dev/comandos.html)

**Adicionar ao seu servidor:** [link de convite](https://discord.com/oauth2/authorize?client_id=1577517231590473868&scope=bot+applications.commands&permissions=207872) · [Termos de Serviço](https://abaddon.discloud.dev/termos.html) · [Política de Privacidade](https://abaddon.discloud.dev/privacidade.html)

## Índice

- [Rodar a sua própria cópia](#1-criar-o-app-no-discord) (seções 1 a 4)
- [Rolagem de dados](#5-rolagem-de-dados) · [Comandos](#6-comandos) · [Fluxo da ordem de jogada](#7-fluxo-da-ordem-de-jogada)
- [Hospedar na Discloud](#9-hospedar-na-discloud) · [Site](#10-site-termos-e-privacidade) · [Estrutura do repositório](#estrutura-do-repositório)
- [Próximas funcionalidades](#próximas-funcionalidades)

## Próximas funcionalidades

Planejadas, **ainda não disponíveis**:

- **Dashboard HTML** para personalizar o Abaddon em cada servidor.
- **Novas funcionalidades:**
  - mensagem que atribui cargo pelo emoji;
  - abertura de ticket;
  - mensagens automáticas;
  - mensagens com gatilho.
- **Integração com sites de fichas:** odr-forge e KoB Sheets.
- E mais.

## 1. Criar o app no Discord

1. Acesse o [Discord Developer Portal](https://discord.com/developers/applications) → **New Application**.
2. Aba **Bot** → **Reset Token** e copie o token (ele vai no `.env`, nunca no código).

## 2. Ativar a Message Content Intent

Em **Bot → Privileged Gateway Intents**, ative **Message Content Intent**. Ela é necessária para a rolagem no chat (o bot precisa ler `1d20`) e para o sticky tracker, que conta os caracteres das mensagens do canal para decidir quando repostar o painel.

## 3. Convidar o bot

Em **OAuth2 → URL Generator**, marque os escopos `bot` e `applications.commands` e as permissões:

- Ver Canal
- Enviar Mensagens
- Ler Histórico de Mensagens
- Gerenciar Mensagens
- **Mencionar @everyone, @here e todos os cargos** — sem ela, o cabeçalho da coleta (`ROLEM SEUS DADOS: @everyone`) aparece, mas não notifica ninguém.

Abra a URL gerada e escolha o servidor.

## 4. Instalar e rodar (Windows / PowerShell)

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env   # depois edite o .env e preencha DISCORD_TOKEN
.\.venv\Scripts\python.exe -m bot
```

Variáveis do `.env`:

| Variável | Obrigatória | Padrão | Uso |
| :-- | :-- | :-- | :-- |
| `DISCORD_TOKEN` | sim | — | token do bot |
| `DATABASE_PATH` | não | `data/rpg.sqlite3` | arquivo SQLite |

Os comandos de barra são registrados **globalmente**: valem em todo servidor em que o bot entrar. Comando novo ou alterado pode levar até uma hora para aparecer no Discord (reiniciar o aplicativo do Discord costuma adiantar). Cada servidor tem os próprios dados: personagens são do servidor; mesa, principal e ordem são do chat.

Sem `DISCORD_TOKEN`, o bot encerra com uma mensagem de erro e código de saída 1.

## 5. Rolagem de dados

Mande uma mensagem que **comece** com uma expressão de dados e o bot responde em texto, sem embed:

```
` 34 ` ⟵ [**20**, 14] 2d20
```

O total vem entre crases; depois da seta, cada dado. Máximos e mínimos naturais (`20` num d20, `1`) saem em **negrito**; dados descartados saem ~~riscados~~. Os dados aparecem do maior para o menor (com `ns`, na ordem em que saíram).

| Você manda | O bot responde (exemplo) | O que faz |
| :-- | :-- | :-- |
| `1d20+5` | `` ` 19 ` ⟵ [14] 1d20 + 5 `` | aritmética: `+ - * /` e parênteses, `(2d6+4)*2` |
| `2#d20` | duas linhas: `` ` 1 ` ⟵ [**1**] 1d20 `` e `` ` 13 ` ⟵ [13] 1d20 `` | `N#` repete a expressão N vezes (até 20) |
| `4d6kh3` | `` ` 14 ` ⟵ [**6**, 5, 3, ~~1~~] 4d6kh3 `` | keep/drop: `kh`/`k` mantém os maiores, `kl` os menores, `dl`/`d` descarta os menores, `dh` os maiores (`2d20kh1` = vantagem) |
| `1d6!` | `` ` 14 ` ⟵ [**6**, **6**, 2] 1d6! `` | explosão: o máximo rola mais um dado; `2d6!5` explode em 5 ou mais |
| `2d6r1` | `` ` 9 ` ⟵ [5, 4, ~~1~~] 2d6r1 `` | reroll: rerrola 1 (`r<3`, `r>=5`…); `ro` rerrola uma vez só |
| `3d10>=7` | `` ` 2 sucessos ` ⟵ [**10**, **8**, 3] 3d10 >= 7 `` | contagem de sucessos (também `10d6>>4`) |
| `1d20+5>=15` | `` ` 19 ` ⟵ [14] 1d20 + 5 >= 15 → **Sucesso!** `` | comparação do total |
| `1d20 ataque` | `` 'ataque', ` 17 ` ⟵ [17] 1d20 `` | comentário: o que vier depois de um espaço ou de `#` |
| `&2+2` | `` ` 4 ` ⟵ 2 + 2 `` | `&` força conta sem dados (sem `&`, `2+2` no chat é ignorado) |
| `4dF`, `d%`, `3d6ns` | `` ` 1 ` ⟵ [+, +, 0, -] 4dF `` | dado Fate, d100 e "não ordenar" |
| `2d20c19` | `` ` 26 ` ⟵ [**19**, 7] 2d20c19 `` | critrange: negrito em `>= 19` (e em 1). Não combina com keep/drop |
| `4d6--2` | `` ` 7 ` ⟵ [**4**, 3, 1, **-1**] 4d6--2 `` | `++N` / `--N` somam ou subtraem de **cada** dado (`1d20--2` é por dado; `1d20 - -2`, com espaços, é conta) |
| `2d6daro` | `` ` 13 ` ⟵ [5, 3, 3, 2] 2d6daro `` | "and roll over" (Tunnels & Trolls): enquanto o lote sai todo igual, rola mais um. `aro` (2+ dados), `daro` (2), `taro` (3) |
| `B4` | `` ` 2 sucessos ` ⟵ [**5**, **4**, 2, 1] 4d6 >> 4 `` | Burning Wheel: `B` (4+), `G` (3+), `W` (2+), com `!` para explodir (`G3!`). Letra **maiúscula** e só sozinho (`3#B4` e `B4 teste` valem; `B4+1` não) |

- Maiúsculas e minúsculas tanto faz (`D20`), exceto no Burning Wheel. Dentro de um termo de dados não pode haver espaço (`1d20kh1`, não `1d20 kh1`).
- Mensagens que não começam com uma expressão (`oi`, `rolo 1d20`, `b4 eu vou`) são ignoradas. Fora dos limites (até 100 dados por termo, 2 a 1000 faces, 500 dados por mensagem, números até 1.000.000, 20 níveis de parênteses) o bot responde com `❌` e o motivo.
- A resposta é um *reply* que destaca a mensagem em amarelo **para quem rolou** (como no Rollem), sem nenhum `@` no texto. Ninguém mais é notificado, mesmo que o comentário tenha `@everyone`, cargos ou menções. Erros (`❌`) não destacam.
- `/rolar expressao` faz o mesmo, com resposta pública; ali `2+2` (sem dados) também é aceito.

**Aleatoriedade.** Os dados usam `random.SystemRandom`, o gerador criptográfico do sistema operacional (`os.urandom`): não há semente, nada é reaproveitado entre rolagens e nenhum valor é "ajustado". Sequências que parecem estranhas (três 1 seguidos) acontecem com a frequência que a matemática prevê; a suíte de testes tem um teste estatístico de uniformidade.

Ficou de fora da sintaxe do Rollem: `ore#`, `fortune#`, `s#`, agrupamentos e rolagens no meio do texto (`[d20]`).

## 6. Comandos

São treze comandos. Jogador (respostas só para quem usou):

| Comando | Efeito |
| :-- | :-- |
| `/rolar expressao` | Rola a expressão (mesma sintaxe do chat). Resposta pública. |
| `/vincular nome [jogador]` | Vincula **mais um** personagem a você (até 10 por servidor). Nome repetido (sem diferenciar maiúsculas) não duplica. Com `jogador`, o **mestre** vincula o personagem a outra pessoa. |
| `/desvincular [jogador]` | Abre uma lista com os seus personagens; escolha qual remover. Com `jogador`, o **mestre** remove um personagem de outra pessoa. |
| `/listar` | Lista, numerados, os seus personagens, com ⭐ no principal **deste chat**. Se o chat tem mesa com nome, o título mostra o nome da mesa. |
| `/principal [jogador]` | Escolhe o personagem **principal deste chat**: quem tem dois ou mais entra na ordem com ele ao rolar, sem a pergunta. A opção "Nenhum (perguntar sempre)" desfaz. Em cada chat (mesa) o principal pode ser diferente. Com `jogador`, o **mestre** escolhe o principal de outra pessoa. |
| `/editar [jogador]` | Muda o nome de um dos seus personagens: escolha qual numa lista e corrija o nome num formulário que já vem com o nome atual (serve para acertar maiúsculas, como `ethan` → `Ethan`). O personagem continua o mesmo (inclusive como principal), e o nome novo aparece na hora nas ordens de jogada abertas. Com `jogador`, o **mestre** renomeia um personagem de outra pessoa. |
| `/sair` | Tira você da ordem de jogada do canal (em qualquer fase). |

As respostas só para você (avisos, erros, confirmações) **somem sozinhas** em 8 segundos; o `/listar` e as listas de escolha (`/desvincular`, `/principal`, `/editar`, o seletor do 🩸) em 60 segundos. Depois de escolher, a lista vira a confirmação e some em 8 segundos.

Mestre:

| Comando | Efeito |
| :-- | :-- |
| `/mestre [mesa] [jogador]` | Registra o **mestre fixo deste chat** (a mesa) e, com `mesa`, dá nome a ela (ex.: `RPG TAL`, até 80 caracteres). Chat sem mesa: quem usa vira o mestre (indicar outra pessoa exige *Gerenciar Mensagens*). Chat com mesa: só o mestre atual ou quem tem *Gerenciar Mensagens* muda; `jogador` passa o posto, e sem `mesa` o nome fica. Se há ordem aberta, o mestre dela muda junto. |
| `/ordem [pois]` | Abre uma ordem **vazia** no canal, em coleta de iniciativas, chamando `@everyone`. Sem mesa, quem usa vira o mestre da ordem; com mesa, só o mestre do chat abre, e o mestre da ordem é o da mesa. `pois`: pontos de interesse separados por vírgula. Se o canal já tem ordem, avisa e reposta o painel no fim do chat. |
| `/rerolar jogador` | A **próxima** rolagem desse jogador vira a nova iniciativa dele (vale mesmo com a rodada travada). Posta uma mensagem chamando só ele. |
| `/remover personagem` | Tira um personagem ou NPC da ordem (com autocomplete). |
| `/posicao personagem nova_posicao` | Move para a posição escolhida (1 = primeiro). Quem estava na vez continua na vez. Na coleta, o ▶️ reordena tudo por iniciativa, então o ajuste manual é para depois dele. |
| `/modificar-dados personagem [valor]` | Troca o `[XX]` de uma linha (com autocomplete) e a reposiciona pela iniciativa nova; quem estava na vez continua na vez. Sem `valor`, a linha fica `[--]` no lugar onde está. Vale em qualquer fase. |

"Mestre" de um chat é o mestre da **mesa** (`/mestre`), o mestre da ordem aberta no canal, ou quem tem **Gerenciar Mensagens** no canal. Com o parâmetro `jogador`, o mestre age sobre os personagens de outro jogador em `/vincular`, `/desvincular`, `/principal` e `/editar`. Vincular ou desvincular não mexe em quem já está numa ordem; `/editar` troca o nome também nas ordens abertas.

**Cada servidor tem os próprios dados**: os personagens são por servidor (o mesmo jogador tem listas separadas em servidores diferentes); mesas, principais e ordens de jogada são por canal.

## 7. Fluxo da ordem de jogada

1. **Coleta** — o mestre usa `/ordem`. Cada jogador com personagem vinculado rola no chat (ou com `/rolar`) e entra com o resultado como iniciativa; rolar de novo troca o valor e reordena do maior para o menor. Quem tem dois ou mais personagens entra com o **principal deste chat** (`/principal`); sem principal, recebe uma lista para escolher qual entra (só a pessoa que rolou pode escolher; a lista some depois da escolha ou em 3 minutos). Quem rola sem personagem vinculado recebe, uma vez por ordem, a dica `Rode /vincular [nome]` (no chat ela some sozinha em 12 segundos; no `/rolar` sai só para a pessoa); o mestre nunca recebe a dica. NPCs entram pelo 👤, já com a iniciativa rolada em segredo. Em contagem de sucessos entra o número de sucessos; com `2#`, a última linha; `&2+2` nunca entra.
2. **▶️** — o mestre ordena do maior para o menor e trava as iniciativas: começa a `RODADA #01`. A partir daqui, rolagens comuns **não** mexem no painel; o bot só responde os dados. Exceção: `/rerolar @jogador` (só a próxima rolagem daquele jogador). O 👤 continua valendo: o NPC entra na posição da iniciativa dele, e a vez continua com quem estava.
3. **Rodadas** — ⏩ passa o turno (a rodada sobe ao fechar o ciclo) e ⏪ volta. As iniciativas não mudam ao virar a rodada.
4. **➕ (quem chegou atrasado)** — com a rodada em andamento, o mestre reabre a entrada: o cabeçalho passa a mostrar `➕ AGUARDANDO INICIATIVA...`. Quem **ainda não está** na ordem e tem personagem entra ao rolar (mesmas regras da coleta), já na posição da iniciativa e sem tirar a vez de ninguém; quem **já está** rola normalmente e nada muda. Enquanto a entrada está aberta, ⏩ e ⏪ ficam parados. O **▶️** fecha a entrada e a rodada segue de onde estava, com a mesma pessoa na vez.
5. **❌** — finaliza: a mensagem do painel fica no chat como histórico, com `ENCERRADO ✅` e sem botões.

Um jogador ocupa no máximo uma linha. Para trocar de personagem na coleta, o mestre usa `/remover` e o jogador rola de novo. Para sair da ordem, o próprio jogador usa `/sair`.

### Os aspectos do painel

Coleta:

````
### ORDEM DE JOGADA  |   AGUARDANDO INICIATIVA...  |  👉 __ROLEM SEUS DADOS:__ @everyone
```text
   Olivia                     [16]     |
   Ethan                      [15]     |
```
_[] dados         //      () estado atual_
````

Rodada (`->` marca quem está na vez):

````
### ORDEM DE JOGADA  |   RODADA #01  |  👉 __PRÓXIMO A ROLAR:__ @Olivia
```text
-> Olivia                     [16]     |
   Ethan                      [15]     |   (MACHUCADO)
   Stefhany                   [09]     |
   Noah                       [08]     |   (DESMAIADO)
   Shane                      [01]     |
```
_[] dados         //      () estado atual_
### 🔍  PONTOS DE INTERESSE:
```text
-  Cama
-  Armário
```
````

Entrada reaberta (➕) na rodada 2: o corpo continua com `->` em quem está na vez, e o cabeçalho fica `### ORDEM DE JOGADA  |   RODADA #02  |  ➕ AGUARDANDO INICIATIVA...`.

Encerrado: o mesmo corpo, sem `->`, com o cabeçalho `### ORDEM DE JOGADA  |   RODADA #04  |  ENCERRADO ✅`.

Os pontos de interesse só aparecem quando existem.

### Botões (oito, todos cinza, só com o emoji)

Primeira linha: ⏪ ▶️ ⏩ (o play no meio). Segunda linha: 👤 🩸 🔎 ➕ ❌.

| Botão | Quem | Efeito |
| :-- | :-- | :-- |
| ⏪ Voltar turno | mestre | Volta um turno (do primeiro da rodada, para o último da anterior) e reposta chamando quem voltou a ser a vez. |
| ▶️ Iniciar / retomar | mestre | Na coleta: ordena, trava as iniciativas e começa a rodada 1; reposta o painel chamando o primeiro. Com a entrada reaberta (➕): fecha a entrada e a rodada segue de onde estava, chamando quem já era a vez. |
| ⏩ Passar turno | mestre ou o jogador da vez | Avança (a rodada sobe depois do último) e reposta chamando o próximo. |
| 👤 Adicionar NPC | mestre | Pede o nome e a iniciativa (já vem `1d20`; aceita `1d20+3`, `2d20kh1` ou um número fixo como `15`). O bot rola **em segredo**, sem nada no chat, e o NPC aparece direto na tabela, na posição certa. Nome repetido ganha número (`Goblin`, `Goblin 2`, `Goblin 3`). Vale na coleta e na rodada. |
| 🩸 Condição / Estado | mestre (qualquer linha) ou jogador (a própria) | Escreve o estado atual; vazio limpa. |
| 🔎 Pontos de Interesse | mestre ou quem está na ordem | Abre a lista atual, um por linha: edite, acrescente ou apague linhas e envie. |
| ➕ Reabrir a entrada | mestre | Para quem chegou depois, com a rodada em andamento: quem ainda não está na ordem entra ao rolar. O ▶️ fecha a entrada. |
| ❌ Finalizar sessão | mestre | Encerra: o painel perde os botões e fica como histórico. |

Os botões não mandam confirmação quando dão certo: o resultado já aparece no painel. Só avisos (sem permissão, painel desatualizado, rodada que ainda não começou…) aparecem, só para quem clicou, e somem sozinhos.

Notificações: só a primeira postagem do `/ordem` chama `@everyone`; ▶️, ⏩ e ⏪ notificam só quem é a vez; `/rerolar` menciona só o alvo; a resposta de rolagem destaca só quem rolou. Reposições e edições no lugar nunca notificam. Ao repostar, o painel novo sai primeiro e o antigo é apagado logo depois (por um instante os dois aparecem; o antigo responde "painel desatualizado"). O painel é repostado no fim do chat a cada 6 mensagens ou 500 caracteres no canal (as respostas do bot contam; o próprio painel não), sem notificar.

## 8. Atualizando da v1 / v2 / v3 / v4 / v4.1

Bancos antigos abrem direto: na primeira execução o bot acrescenta as colunas novas (`phase` na cena, `awaiting_roll_from` no participante, `is_default` no personagem — coluna que, desde a v4.2, fica no banco sem uso) e reconstrói a tabela de personagens sem a regra de "um personagem por jogador", mantendo os ids (cor e avatar, da v1/v2, somem nessa etapa). Depois cria as tabelas da v4.2: `game_tables` (mesas por canal) e `channel_defaults` (principal de cada jogador em cada canal; apagar um personagem apaga junto o principal dele em todos os canais). **Os principais escolhidos na v4.1 não são migrados**: eram do servidor inteiro e não há canal para associar, então cada jogador escolhe de novo com `/principal` em cada chat. Ordens que já estavam abertas continuam como rodada em andamento, com os valores dos colchetes como iniciativas. Painéis antigos que ainda estejam no chat são reconhecidos pelo sticky e trocados pelo painel novo na primeira atualização. Banco em arquivo passa a usar o modo WAL do SQLite (gravações mais rápidas; aparecem os arquivos `-wal` e `-shm` ao lado do banco).

O terminal mostra, em nível INFO, quanto tempo cada resposta de rolagem e cada repostagem do painel levaram (em ms), para achar demoras.

## 9. Hospedar na Discloud

O repositório já traz o que a [Discloud](https://docs.discloud.com/) pede: `discloud.config` na raiz (`TYPE=bot`, `MAIN=main.py`), `main.py` (faz o mesmo que `python -m bot`) e `requirements.txt`.

1. **Pare o bot local antes.** O mesmo token rodando em dois lugares faz o bot responder tudo em dobro.
2. Gere o pacote:
   ```powershell
   .\.venv\Scripts\python.exe tools\empacotar.py
   ```
   Sai `_deploy\abaddon-bot.zip` com `bot/`, `main.py`, `requirements.txt` e `discloud.config`. O `.env` **nunca** entra no pacote.
3. No painel da Discloud: **Applications → + Upload → Upload ZIP** e envie o `abaddon-bot.zip`.
4. Em **Variables** do app, crie `DISCORD_TOKEN` com o token do bot e use **Rebuild** (a variável só passa a valer depois de um rebuild ou de um novo envio).
5. Confira os logs: devem aparecer `N comandos sincronizados globalmente` e `Conectado como ...`.

Para atualizar o código depois, gere o pacote de novo e use **Commit** no app. Segundo a documentação da Discloud, o commit só substitui os arquivos enviados e os demais ficam como estão; como o pacote não leva a pasta `data/`, o banco (`data/rpg.sqlite3`) não é sobrescrito. Mesmo assim, faça um **Backup** pelo painel antes de cada atualização.

- **Levar os dados locais:** só no primeiro envio, `tools\empacotar.py --com-dados` inclui uma cópia do banco local. Não use essa opção em atualizações: ela substitui o banco da hospedagem.
- **Memória:** o `discloud.config` pede `RAM=256`. O mínimo para bot é 100, mas o bot já ocupa perto disso em uso normal; se o app for parado por falta de memória, aumente o valor conforme o seu plano.
- **Versão do Python:** `VERSION=latest`. O código precisa de 3.11 ou mais novo.

## 10. Site (Termos e Privacidade)

A pasta `site/` é um site estático (HTML e CSS, sem build, sem cookies e sem recursos externos) com a página inicial, o guia de comandos, os Termos de Serviço e a Política de Privacidade, no ar em <https://abaddon.discloud.dev/>. O texto vem de `docs/site_conteudo.md`.

O link de convite do bot e o do servidor de suporte estão na tabela "Dados fixos" de `docs/site_conteudo.md` e repetidos nas três páginas; se um deles mudar, troque nos quatro arquivos.

O site é publicado na Discloud (exige plano Platinum ou superior): crie o subdomínio em **Domínios → + Criar subdomínio**, ponha o mesmo nome em `ID=` no `site/discloud.config`, rode `tools\empacotar.py` e envie o `_deploy\abaddon-site.zip` como um app separado. O endereço fica em `.discloud.app` ou `.discloud.dev` (a Discloud escolhe).

Depois de publicado, preencha no [Developer Portal](https://discord.com/developers/applications) → **General Information** os campos **Terms of Service URL** (`.../termos.html`) e **Privacy Policy URL** (`.../privacidade.html`).

## Testes

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -v
```

## Estrutura do repositório

```
bot/                 código do bot (domain → repositories → ui → cogs → client)
tests/               suíte pytest (não precisa do Discord)
site/                site estático: início, termos e privacidade
tools/empacotar.py   gera os .zip para a Discloud em _deploy/
docs/                texto-fonte do site
main.py              ponto de entrada para a hospedagem (igual a `python -m bot`)
discloud.config      configuração do app do bot na Discloud
.env.example         modelo do .env (o .env real nunca vai para o repositório)
LICENSE              licença MIT
```

Ficam fora do repositório (`.gitignore`): `.env`, `.venv/`, `data/` (banco), `_deploy/`, `temp/` e `docs/contract.md` (documento interno de desenvolvimento).

## Licença

[MIT](LICENSE).

## Arquitetura: camada Repository

`bot/domain/` é lógica pura (sem `discord`): modelos, motor de dados, ordem de jogada, layout do painel e sticky. Cogs e views dependem apenas dos `Protocol`s em `bot/repositories/base.py` (`CharacterRepository`, `SessionRepository`, `TableRepository`), injetados pelo `bot/client.py`. A implementação atual é SQLite (`bot/repositories/sqlite.py`); no futuro ela pode ser trocada por um cliente `httpx` da API FastAPI do projeto `odr-forge` sem mexer em cogs, views ou domínio.
