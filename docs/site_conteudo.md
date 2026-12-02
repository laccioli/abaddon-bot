# Conteúdo do site da AYLA (fonte única de texto)

Site estático de três páginas, em português do Brasil. Todo texto visível vem daqui, **sem inventar nem resumir** as seções legais. O que está entre `[[ ]]` é marcador que o dono do projeto ainda vai preencher e deve aparecer no HTML exatamente como está na tabela abaixo.

## Dados fixos

| Item | Valor |
| :-- | :-- |
| Nome do bot | `AYLA` |
| Link "Adicionar ao servidor" | `https://discord.com/oauth2/authorize?client_id=1577517231590473868&scope=bot+applications.commands&permissions=207872` |
| Link do servidor de suporte (marcador) | `https://discord.gg/CONVITE-DO-SUPORTE` |
| Última atualização dos documentos | 2 de dezembro de 2026 |
| Hospedagem do bot | Discloud |

O link do servidor de suporte é um marcador: use exatamente `https://discord.gg/CONVITE-DO-SUPORTE` em todo lugar em que ele aparece, para ser trocado de uma vez só depois.

## Navegação (igual nas três páginas)

- Marca: `AYLA` (leva a `index.html`)
- Links: `Início` (`index.html`), `Termos de Serviço` (`termos.html`), `Privacidade` (`privacidade.html`), `Suporte` (link do servidor de suporte)
- Botão: `Adicionar ao servidor` (link de convite)

Rodapé (igual nas três páginas): `AYLA · bot de Discord para RPG de mesa` · `Termos de Serviço` · `Política de Privacidade` · `Suporte`. Linha final: `AYLA não é afiliada ao Discord. Discord é marca da Discord Inc.`

## Página 1 — `index.html`

**`<title>`:** `AYLA · ordem de jogada e dados para RPG no Discord`
**Descrição (meta):** `Bot de Discord para mesas de RPG: rolagem de dados direto no chat e painel de ordem de jogada com botões.`

**Chamada principal**

- Título: `AYLA`
- Frase: `Ordem de jogada e dados para a sua mesa de RPG, direto no chat do Discord.`
- Botão principal: `Adicionar ao servidor`
- Link secundário: `Servidor de suporte`

**Demonstração** (bloco monoespaçado, é a cara do bot; reproduzir exatamente, com os espaços):

```text
ORDEM DE JOGADA  |   RODADA #02  |  👉 PRÓXIMO A ROLAR: @Ethan

-> Ethan                      [15]     |   (MACHUCADO)
   Lobo                       [12]     |
   Olivia                     [09]     |
   Noah                       [04]     |   (ESCONDIDO)

[] dados         //      () estado atual

PONTOS DE INTERESSE:
-  Porta trancada
-  Alavanca na parede
```

E, ao lado ou abaixo, um exemplo de rolagem:

```text
você:  2d20kh1+5 ataque
AYLA:  ` 23 ` ⟵ [18, 7] 2d20kh1+5 ataque
```

**O que a AYLA faz** (quatro itens, cada um com título e uma frase):

1. `Dados no chat` — `Digite 1d20+5, 4d6kh3 ou 3d10>=7 direto na conversa. A sintaxe é a mesma do Rollem.`
2. `Ordem de jogada` — `/ordem abre a coleta; cada jogador entra ao rolar a iniciativa e o painel se organiza sozinho.`
3. `Painel com botões` — `Passar e voltar turno, adicionar NPC com rolagem secreta, marcar estados e pontos de interesse.`
4. `Mesa por chat` — `Cada chat pode ter seu mestre e cada jogador escolhe o personagem principal daquela mesa.`

**Como começar** (lista numerada):

1. `Adicione a AYLA ao seu servidor.`
2. `Cada jogador usa /vincular nome para registrar o personagem.`
3. `O mestre usa /ordem e todos rolam a iniciativa no chat.`
4. `O mestre aperta ▶️ e a rodada começa.`

**Aviso curto antes do rodapé:** `Ao adicionar ou usar a AYLA você concorda com os Termos de Serviço e com a Política de Privacidade.` (com os dois links)

## Página 2 — `termos.html`

**`<title>`:** `Termos de Serviço · AYLA`
**Título da página:** `Termos de Serviço`
**Linha abaixo do título:** `Última atualização: 2 de dezembro de 2026`

### 1. Aceitação
Ao adicionar a AYLA a um servidor ou usar qualquer comando ou função dela, você concorda com estes Termos de Serviço e com a Política de Privacidade. Se não concordar, não use o bot e remova-o do seu servidor.

### 2. O que é a AYLA
A AYLA é um bot de Discord para sessões de RPG de mesa. Ela rola dados a partir de mensagens do chat e de comandos, guarda os personagens que os jogadores vinculam e mantém um painel de ordem de jogada em cada chat.

### 3. Quem pode usar
Para usar a AYLA você precisa ter uma conta no Discord e cumprir os Termos de Serviço e as Diretrizes da Comunidade do Discord, inclusive a idade mínima exigida pelo Discord no seu país. Quem adiciona a AYLA a um servidor é responsável por ter permissão para isso naquele servidor.

### 4. Uso aceitável
Você concorda em não:

- usar a AYLA para assediar, ameaçar ou prejudicar outras pessoas, nem para publicar conteúdo ilegal;
- tentar derrubar, sobrecarregar ou explorar falhas do bot, por exemplo com envio automatizado de comandos em massa;
- tentar obter dados de outros usuários por meio do bot;
- usar a AYLA de forma que viole as regras do Discord ou a lei.

O acesso ao bot pode ser limitado ou bloqueado para usuários ou servidores que descumprirem estes termos.

### 5. Conteúdo que você fornece
Nomes de personagens, nomes de mesas, estados e pontos de interesse são escritos por você e continuam sendo seus. Ao enviá-los, você autoriza a AYLA a guardá-los e exibi-los no servidor em que foram criados, apenas para o funcionamento do bot. Você é responsável pelo conteúdo que envia.

### 6. Disponibilidade
A AYLA é oferecida gratuitamente, no estado em que se encontra, sem garantia de funcionamento contínuo. O bot pode ficar fora do ar, perder dados em caso de falha ou ter funções alteradas ou removidas a qualquer momento, sem aviso prévio.

### 7. Resultados dos dados
As rolagens usam o gerador de números aleatórios do sistema operacional. A AYLA é uma ferramenta de entretenimento e não deve ser usada para apostas, sorteios com valor financeiro ou qualquer decisão com consequência real.

### 8. Limitação de responsabilidade
Na medida permitida pela lei, os responsáveis pela AYLA não respondem por danos indiretos, perda de dados ou qualquer prejuízo decorrente do uso ou da impossibilidade de uso do bot.

### 9. Encerramento
Você pode parar de usar a AYLA a qualquer momento removendo o bot do servidor. Para pedir a exclusão dos seus dados, veja a Política de Privacidade.

### 10. Alterações
Estes termos podem ser atualizados. A data no topo indica a versão em vigor, e continuar usando a AYLA depois de uma alteração significa que você aceita a nova versão.

### 11. Contato
Dúvidas sobre estes termos: fale com a gente no servidor de suporte. (link do servidor de suporte no texto `servidor de suporte`)

## Página 3 — `privacidade.html`

**`<title>`:** `Política de Privacidade · AYLA`
**Título da página:** `Política de Privacidade`
**Linha abaixo do título:** `Última atualização: 2 de dezembro de 2026`

### 1. Resumo
A AYLA guarda só o necessário para a ordem de jogada e os personagens funcionarem. Ela não guarda o texto das suas mensagens, não vende dados e não usa dados para publicidade.

### 2. Dados que a AYLA guarda

- **Identificadores do Discord:** o ID da sua conta, o ID do servidor e o ID do chat em que você usa o bot, além do ID da mensagem do painel de ordem de jogada.
- **Personagens:** os nomes que você registra com `/vincular` e qual deles é o seu principal em cada chat.
- **Mesas:** o nome da mesa e quem é o mestre de cada chat, quando alguém usa `/mestre`.
- **Ordem de jogada em andamento:** os nomes dos participantes, as iniciativas, os estados e os pontos de interesse escritos pelo mestre e pelos jogadores, a rodada e de quem é a vez.

A AYLA não guarda nome de usuário, apelido, avatar, e-mail, endereço IP nem qualquer dado de pagamento.

### 3. Conteúdo das mensagens
Para rolar dados sem comando, a AYLA lê as mensagens dos chats em que está presente e verifica se o texto é uma rolagem, como `1d20+5`. Enquanto há uma ordem de jogada aberta no chat, ela também conta a quantidade de mensagens e de caracteres para decidir quando levar o painel de volta ao fim da conversa. Essa leitura acontece na memória, no momento em que a mensagem chega: **o texto das mensagens não é guardado** nem enviado a terceiros.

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

Remover a AYLA de um servidor não apaga automaticamente os dados daquele servidor; para isso, faça um pedido de exclusão.

### 8. Seus direitos
Você pode ver os seus personagens com `/listar` e apagá-los com `/desvincular`. Também pode pedir, pelo servidor de suporte, uma cópia ou a exclusão de todos os dados ligados à sua conta ou ao seu servidor. Atendemos os pedidos nos termos da Lei Geral de Proteção de Dados (Lei nº 13.709/2018). (link no texto `servidor de suporte`)

### 9. Segurança
O banco de dados fica em ambiente de acesso restrito aos responsáveis pelo bot. Nenhum sistema é totalmente seguro, mas guardar poucos dados é a principal medida de proteção.

### 10. Crianças e adolescentes
A AYLA é destinada a pessoas que podem usar o Discord de acordo com a idade mínima exigida pela plataforma. Não coletamos conscientemente dados de quem está abaixo dessa idade.

### 11. Este site
Este site é estático: não usa cookies, formulários nem ferramentas de análise ou rastreamento.

### 12. Alterações
Esta política pode ser atualizada. A data no topo indica a versão em vigor.

### 13. Contato
Dúvidas ou pedidos sobre os seus dados: fale com a gente no servidor de suporte. (link no texto `servidor de suporte`)
