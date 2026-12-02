"""Comandos da ordem de jogada (`/ordem`, `/rerolar`, `/remover`, `/posicao`,
`/modificar-dados`, `/mestre`, `/sair`) e o listener do sticky."""

import logging
from typing import Final

import discord
from discord import app_commands
from discord.ext import commands

from bot.domain.models import (
    MAX_NAME_LENGTH,
    MAX_PARTICIPANTS,
    GameTable,
    Participant,
    PointOfInterest,
    Scene,
    ScenePhase,
)
from bot.domain.tracker_layout import format_roll, parse_points_of_interest
from bot.domain.turn_order import (
    clear_initiative,
    move_participant,
    remove_participant,
    request_reroll,
    set_initiative,
)
from bot.ui.tracker import MAX_CAPTURED_ROLL, MIN_CAPTURED_ROLL, SceneService, everyone_mentions
from bot.ui.views import MSG_GM_ONLY, MSG_NO_ORDER, is_channel_gm, ping_for, reply_ephemeral

log = logging.getLogger(__name__)

Interaction = discord.Interaction[discord.Client]

MSG_GUILD_ONLY: Final[str] = "Este comando só funciona em canal de servidor."
MSG_NOT_FOUND: Final[str] = "Participante não encontrado. Escolha um da lista."


def message_text_length(message: discord.Message) -> int:
    """Texto da mensagem + texto de embeds (se houver) para o sticky tracker."""
    return len(message.content) + sum(len(embed) for embed in message.embeds)


async def _reply(interaction: Interaction, text: str) -> None:
    """Resposta efêmera, sem notificar ninguém, que some sozinha em `EPHEMERAL_TTL`."""
    await reply_ephemeral(interaction, text)


def _escape(text: str) -> str:
    return discord.utils.escape_markdown(text)


def _index_of(participants: list[Participant], target: Participant) -> int:
    """Posição pelo objeto (identidade), não por igualdade de campos."""
    return next(index for index, participant in enumerate(participants) if participant is target)


def _turn_after_list_change(scene: Scene, turn_index: int) -> int:
    """Na coleta a vez não existe (`0`); nas fases `ACTIVE` e `REOPENED`, acompanha a pessoa."""
    return 0 if scene.phase == ScenePhase.COLLECTING else turn_index


def normalize_table_name(text: str) -> str:
    """Nome da mesa: espaços colapsados e `strip`."""
    return " ".join(text.split())


def table_summary(table: GameTable) -> str:
    """`mesa **Nome** — mestre: <@id>` (ou só o mestre, sem nome)."""
    master = f"mestre: <@{table.gm_user_id}>"
    if table.name:
        return f"mesa **{_escape(table.name)}** — {master}"
    return f"mesa sem nome — {master}"


def reroll_text(user_id: int, name: str) -> str:
    return (
        f"🎲 <@{user_id}>, role de novo: sua próxima rolagem vira a iniciativa de "
        f"**{_escape(name)}**."
    )


class OrderCog(commands.Cog):
    def __init__(self, service: SceneService) -> None:
        self.service = service

    async def cog_app_command_error(
        self, interaction: Interaction, error: app_commands.AppCommandError
    ) -> None:
        log.exception("Erro num comando da ordem de jogada.", exc_info=error)
        try:
            await _reply(interaction, "⚠️ Algo deu errado ao executar o comando. Tente de novo.")
        except discord.HTTPException:
            log.warning("Não consegui avisar o usuário sobre o erro.", exc_info=True)

    async def _load_as_gm(self, interaction: Interaction, channel_id: int) -> Scene | None:
        """Carrega a ordem do canal e confere se quem chamou é o Mestre do canal (mesa, ordem
        ou *Gerenciar Mensagens*; já dentro do lock).

        Devolve `None` depois de já ter respondido com o erro.
        """
        scene = await self.service.sessions.get_by_channel(channel_id)
        if scene is None:
            await _reply(interaction, MSG_NO_ORDER)
            return None
        if not await self.service.is_channel_gm(
            channel_id, interaction.user.id, interaction.permissions, scene=scene
        ):
            await _reply(interaction, MSG_GM_ONLY)
            return None
        return scene

    # ----------------------------------------------------------------------- /ordem

    @app_commands.command(
        name="ordem",
        description="Abre a ordem de jogada neste canal: quem tem personagem entra ao rolar.",
    )
    @app_commands.describe(pois="Pontos de interesse separados por vírgula (opcional)")
    @app_commands.guild_only()
    async def ordem(self, interaction: Interaction, pois: str | None = None) -> None:
        channel_id = interaction.channel_id
        guild_id = interaction.guild_id
        if channel_id is None or guild_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        points = [PointOfInterest(text=text) for text in parse_points_of_interest(pois or "")]
        coordinator = self.service.coordinator
        user_id = interaction.user.id
        async with coordinator.lock(channel_id):
            existing = await self.service.sessions.get_by_channel(channel_id)
            # v4.2: com mesa no canal, só o Mestre do canal abre a ordem, e o mestre da ordem
            # é o da mesa. Sem mesa, qualquer um abre e vira o mestre da ordem.
            table = await self.service.get_table(channel_id)
            if table is not None and not is_channel_gm(
                table, existing, user_id, interaction.permissions
            ):
                await _reply(
                    interaction,
                    f"Este chat tem mesa: só o mestre (<@{table.gm_user_id}>) ou quem pode "
                    "Gerenciar Mensagens abre a ordem de jogada.",
                )
                return
            gm_user_id = table.gm_user_id if table is not None else user_id
            if existing is not None:
                # Reposta o painel existente no fim do chat (sem notificar), para o ❌ ficar
                # à mão.
                try:
                    await self.service.publish(existing)
                    coordinator.mark_reposted(channel_id)
                except discord.HTTPException:
                    log.warning("Não consegui repostar o painel no canal %s.", channel_id)
                self.service.active_channels.add(channel_id)
                await _reply(
                    interaction,
                    "Este canal já tem uma ordem de jogada ativa. Finalize-a com ❌ no painel "
                    "antes de abrir outra.",
                )
                return
            scene = await self.service.sessions.save(
                Scene(
                    guild_id=guild_id,
                    channel_id=channel_id,
                    gm_user_id=gm_user_id,
                    phase=ScenePhase.COLLECTING,
                    points_of_interest=points,
                )
            )
            try:
                # Única vez em que o `@everyone` do cabeçalho de coleta notifica.
                scene = await self.service.publish(scene, allowed_mentions=everyone_mentions())
            except discord.HTTPException:
                # Sem permissão para postar o painel: desfaz a ordem para não ficar órfã.
                if scene.id is not None:
                    await self.service.sessions.delete(scene.id)
                log.warning("Não consegui postar o painel no canal %s.", channel_id, exc_info=True)
                await _reply(
                    interaction,
                    "❌ Não consegui postar o painel neste canal. Confira se o bot pode "
                    "Ver Canal e Enviar Mensagens.",
                )
                return
            self.service.active_channels.add(channel_id)
            coordinator.mark_reposted(channel_id)
        who = "Você é o mestre." if gm_user_id == user_id else f"O mestre é <@{gm_user_id}> (mesa)."
        await _reply(
            interaction,
            f"✅ Ordem aberta. {who} Quem tem personagem vinculado entra ao rolar os "
            "dados no chat; NPCs entram pelo 👤. Quando todos tiverem rolado, aperte ▶️.",
        )

    # ----------------------------------------------------------------------- /rerolar

    @app_commands.command(
        name="rerolar",
        description="(Mestre) A próxima rolagem do jogador vira a nova iniciativa dele.",
    )
    @app_commands.describe(jogador="Jogador que vai rolar de novo")
    @app_commands.guild_only()
    async def rerolar(self, interaction: Interaction, jogador: discord.Member) -> None:
        channel_id = interaction.channel_id
        if channel_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.service.coordinator.lock(channel_id):
            scene = await self._load_as_gm(interaction, channel_id)
            if scene is None:
                return
            participant = request_reroll(scene, jogador.id)
            if participant is None:
                await _reply(interaction, f"{jogador.mention} não está na ordem.")
                return
            scene = await self.service.sessions.save(scene)
        # Mensagem pública simples, mencionando só esse jogador. O painel não muda.
        await self.service.channel_for(scene).send(
            reroll_text(jogador.id, participant.name), allowed_mentions=ping_for(jogador.id)
        )
        await _reply(interaction, f"🎲 Pedido de nova rolagem enviado a {jogador.mention}.")

    # ----------------------------------------------------------------------- /remover

    @app_commands.command(name="remover", description="(Mestre) Remove alguém da ordem.")
    @app_commands.describe(personagem="Personagem ou NPC que sai da ordem")
    @app_commands.guild_only()
    async def remover(self, interaction: Interaction, personagem: str) -> None:
        channel_id = interaction.channel_id
        if channel_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.service.coordinator.lock(channel_id):
            scene = await self._load_as_gm(interaction, channel_id)
            if scene is None:
                return
            position = find_position(scene, personagem)
            if position is None:
                await _reply(interaction, MSG_NOT_FOUND)
                return
            removed = scene.participants[position]
            scene.participants, turn_index = remove_participant(
                scene.participants, scene.turn_index, position
            )
            scene.turn_index = _turn_after_list_change(scene, turn_index)
            scene = await self.service.sessions.save(scene)
            await self.service.refresh(scene)
        await _reply(interaction, f"🗑️ **{_escape(removed.name)}** saiu da ordem.")

    # ----------------------------------------------------------------------- /posicao

    @app_commands.command(
        name="posicao", description="(Mestre) Move alguém para outra posição na ordem."
    )
    @app_commands.describe(
        personagem="Personagem ou NPC que muda de lugar",
        nova_posicao="Nova posição (1 = primeiro)",
    )
    @app_commands.guild_only()
    async def posicao(
        self,
        interaction: Interaction,
        personagem: str,
        nova_posicao: app_commands.Range[int, 1, MAX_PARTICIPANTS],
    ) -> None:
        channel_id = interaction.channel_id
        if channel_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.service.coordinator.lock(channel_id):
            scene = await self._load_as_gm(interaction, channel_id)
            if scene is None:
                return
            source = find_position(scene, personagem)
            if source is None:
                await _reply(interaction, MSG_NOT_FOUND)
                return
            moved = scene.participants[source]
            scene.participants, turn_index = move_participant(
                scene.participants, scene.turn_index, source, nova_posicao - 1
            )
            scene.turn_index = _turn_after_list_change(scene, turn_index)
            target = _index_of(scene.participants, moved)
            scene = await self.service.sessions.save(scene)
            await self.service.refresh(scene)
        note = (
            " (na coleta, o ▶️ reordena todos por iniciativa)"
            if scene.phase == ScenePhase.COLLECTING
            else ""
        )
        await _reply(
            interaction,
            f"↕️ **{_escape(moved.name)}** agora está na posição {target + 1}{note}.",
        )

    # ----------------------------------------------------------------------- /modificar-dados

    @app_commands.command(
        name="modificar-dados",
        description="(Mestre) Troca o [XX] de alguém na ordem; sem valor, zera para [--].",
    )
    @app_commands.describe(
        personagem="Personagem ou NPC da ordem",
        valor="Nova iniciativa (deixe vazio para zerar para [--])",
    )
    @app_commands.guild_only()
    async def modificar_dados(
        self,
        interaction: Interaction,
        personagem: str,
        valor: app_commands.Range[int, MIN_CAPTURED_ROLL, MAX_CAPTURED_ROLL] | None = None,
    ) -> None:
        channel_id = interaction.channel_id
        if channel_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        async with self.service.coordinator.lock(channel_id):
            scene = await self._load_as_gm(interaction, channel_id)
            if scene is None:
                return
            position = find_position(scene, personagem)
            if position is None:
                await _reply(interaction, MSG_NOT_FOUND)
                return
            target = scene.participants[position]
            if valor is None:
                # Fica com `[--]` no lugar onde está (não reposiciona, não mexe na vez).
                clear_initiative(scene, position)
            else:
                # Reposiciona pela iniciativa nova; nas fases ACTIVE/REOPENED a vez acompanha.
                set_initiative(scene, position, valor)
            new_position = _index_of(scene.participants, target)
            scene = await self.service.sessions.save(scene)
            await self.service.refresh(scene)
        await _reply(
            interaction,
            f"🎲 **{_escape(target.name)}** agora tem `[{format_roll(valor)}]` "
            f"(posição {new_position + 1}).",
        )

    # ----------------------------------------------------------------------- /mestre

    @app_commands.command(
        name="mestre",
        description="Registra o mestre fixo deste chat e, opcionalmente, o nome da mesa.",
    )
    @app_commands.describe(
        mesa="Nome da mesa (ex.: RPG TAL); vazio mantém o nome atual",
        jogador="Quem passa a ser o mestre (padrão: você ou o mestre atual)",
    )
    @app_commands.guild_only()
    async def mestre(
        self,
        interaction: Interaction,
        mesa: app_commands.Range[str, 1, MAX_NAME_LENGTH] | None = None,
        jogador: discord.Member | None = None,
    ) -> None:
        channel_id = interaction.channel_id
        guild_id = interaction.guild_id
        if channel_id is None or guild_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        if jogador is not None and jogador.bot:
            await _reply(interaction, "❌ Um bot não pode ser o mestre da mesa.")
            return
        name: str | None = None
        if mesa is not None:
            name = normalize_table_name(mesa)
            if not 1 <= len(name) <= MAX_NAME_LENGTH:
                await _reply(
                    interaction, f"O nome da mesa precisa ter de 1 a {MAX_NAME_LENGTH} caracteres."
                )
                return
        await interaction.response.defer(ephemeral=True, thinking=True)
        user_id = interaction.user.id
        can_manage = interaction.permissions.manage_messages
        async with self.service.coordinator.lock(channel_id):
            current = await self.service.get_table(channel_id)
            scene = await self.service.sessions.get_by_channel(channel_id)
            if current is None:
                # Sem mesa: quem usa vira o mestre. Com ordem ativa de outro mestre, só ele
                # (ou quem pode Gerenciar Mensagens) registra a mesa (não "rouba" a ordem).
                if scene is not None and not is_channel_gm(
                    None, scene, user_id, interaction.permissions
                ):
                    await _reply(
                        interaction,
                        f"❌ A ordem ativa deste chat tem mestre: <@{scene.gm_user_id}>. Só ele "
                        "(ou quem pode Gerenciar Mensagens) registra a mesa.",
                    )
                    return
                if jogador is not None and jogador.id != user_id and not can_manage:
                    await _reply(
                        interaction,
                        "❌ Para indicar outra pessoa como mestre é preciso poder Gerenciar "
                        "Mensagens. Sem `jogador`, você vira o mestre.",
                    )
                    return
                new_gm = jogador.id if jogador is not None else user_id
                new_name = name or ""
            else:
                is_current_gm = current.gm_user_id == user_id
                if not (is_current_gm or can_manage):
                    await _reply(
                        interaction,
                        f"❌ O mestre deste chat é <@{current.gm_user_id}>. Só ele (ou quem "
                        "pode Gerenciar Mensagens) pode mudar a mesa.",
                    )
                    return
                if jogador is not None:
                    new_gm = jogador.id
                else:
                    new_gm = current.gm_user_id if is_current_gm else user_id
                new_name = current.name if name is None else name
            table = await self.service.save_table(
                GameTable(
                    channel_id=channel_id, guild_id=guild_id, gm_user_id=new_gm, name=new_name
                )
            )
            if scene is not None and scene.gm_user_id != new_gm:
                # O mestre da ordem ativa acompanha o da mesa; o painel muda no lugar.
                scene.gm_user_id = new_gm
                scene = await self.service.sessions.save(scene)
                await self.service.refresh(scene)
        await _reply(interaction, f"🎲 Este chat agora é a {table_summary(table)}.")

    # ----------------------------------------------------------------------- /sair

    @app_commands.command(name="sair", description="Tira você da ordem de jogada deste canal.")
    @app_commands.guild_only()
    async def sair(self, interaction: Interaction) -> None:
        channel_id = interaction.channel_id
        if channel_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        await interaction.response.defer(ephemeral=True, thinking=True)
        user_id = interaction.user.id
        async with self.service.coordinator.lock(channel_id):
            scene = await self.service.sessions.get_by_channel(channel_id)
            if scene is None:
                await _reply(interaction, MSG_NO_ORDER)
                return
            position = next(
                (i for i, participant in enumerate(scene.participants) if participant.user_id == user_id),
                None,
            )
            if position is None:
                await _reply(interaction, "Você não está na ordem de jogada deste canal.")
                return
            removed = scene.participants[position]
            scene.participants, turn_index = remove_participant(
                scene.participants, scene.turn_index, position
            )
            scene.turn_index = _turn_after_list_change(scene, turn_index)
            scene = await self.service.sessions.save(scene)
            await self.service.refresh(scene)
        await _reply(interaction, f"👋 **{_escape(removed.name)}** saiu da ordem.")

    # ----------------------------------------------------------------------- autocomplete

    @remover.autocomplete("personagem")
    async def remover_autocomplete(
        self, interaction: Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        return await self._participant_choices(interaction, current)

    @posicao.autocomplete("personagem")
    async def posicao_autocomplete(
        self, interaction: Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        return await self._participant_choices(interaction, current)

    @modificar_dados.autocomplete("personagem")
    async def modificar_dados_autocomplete(
        self, interaction: Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        return await self._participant_choices(interaction, current)

    async def _participant_choices(
        self, interaction: Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if interaction.channel_id is None:
            return []
        scene = await self.service.sessions.get_by_channel(interaction.channel_id)
        if scene is None:
            return []
        needle = current.casefold().strip()
        choices: list[app_commands.Choice[str]] = []
        for position, participant in enumerate(scene.participants, start=1):
            if participant.id is None or needle not in participant.name.casefold():
                continue
            kind = "NPC" if participant.user_id is None else "Jogador"
            label = f"{position}. {participant.name} ({kind})"
            choices.append(app_commands.Choice(name=label[:100], value=str(participant.id)))
        return choices[:25]

    # ----------------------------------------------------------------------- sticky tracker

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message) -> None:
        try:
            if message.guild is None or message.channel.id not in self.service.active_channels:
                return
            if self.service.is_tracker_message(message):
                return  # o próprio painel nunca conta (mesmo antes de o id novo ser salvo)
            await self.service.coordinator.register_message(
                message.channel.id, message_text_length(message)
            )
        except Exception:
            log.exception("Erro no sticky tracker (mensagem %s).", message.id)


def find_position(scene: Scene, value: str) -> int | None:
    """Aceita o id vindo do autocomplete ou, como reserva, o nome digitado."""
    text = value.strip()
    if text.isdigit():
        for index, participant in enumerate(scene.participants):
            if participant.id == int(text):
                return index
    lowered = text.casefold()
    for index, participant in enumerate(scene.participants):
        if participant.name.casefold() == lowered:
            return index
    return None
