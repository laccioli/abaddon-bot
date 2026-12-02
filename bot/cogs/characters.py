"""Comandos `/vincular`, `/desvincular`, `/listar`, `/principal` e `/editar` (vários
personagens por jogador, com um principal opcional em cada chat).

v4.3: `/editar` renomeia um personagem (mesmo id, mesmo principal) e leva o nome novo às
ordens abertas.

v4.2: o principal é salvo por canal (a mesa daquele chat), e o Mestre do canal pode gerenciar
os personagens de outro jogador com o parâmetro `jogador` (`/vincular`, `/desvincular`,
`/principal`). Sobre si mesmo, nunca é preciso ser mestre.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Final

import discord
from discord import app_commands
from discord.ext import commands

from bot.domain.models import MAX_CHARACTERS_PER_USER, MAX_NAME_LENGTH, Character
from bot.repositories.base import CharacterRepository
from bot.ui.views import (
    EPHEMERAL_TTL,
    LIST_TTL,
    DefaultCharacterView,
    EditCharacterView,
    UnlinkView,
    normalize_name,
    reply_ephemeral,
)

if TYPE_CHECKING:
    from bot.ui.tracker import SceneService

log = logging.getLogger(__name__)

Interaction = discord.Interaction[discord.Client]

MSG_GUILD_ONLY: Final[str] = "Este comando só funciona em servidor."
MSG_OTHER_NEEDS_GM: Final[str] = (
    "❌ Só o mestre deste chat (mesa, ordem ativa ou quem pode Gerenciar Mensagens) mexe nos "
    "personagens de outro jogador."
)
MSG_BOT_TARGET: Final[str] = "❌ Bots não têm personagens."
DEFAULT_MARK: Final[str] = "⭐"


def _escape(text: str) -> str:
    return discord.utils.escape_markdown(text)


async def _reply(
    interaction: Interaction,
    text: str,
    *,
    ttl: float = EPHEMERAL_TTL,
    view: discord.ui.View | None = None,
) -> None:
    """Resposta efêmera, sem notificar ninguém, que some sozinha em `ttl` segundos."""
    await reply_ephemeral(interaction, text, ttl=ttl, view=view)


def format_character_list(owned: list[Character], *, table_name: str = "") -> str:
    """Lista numerada do `/listar`, com `⭐` na frente do principal deste chat.

    Com mesa nomeada no chat, o título traz o nome da mesa.
    """
    lines = [
        f"{index}. {DEFAULT_MARK + ' ' if character.is_default else ''}**{_escape(character.name)}**"
        for index, character in enumerate(owned, start=1)
    ]
    title = (
        f"🎭 Seus personagens — mesa **{_escape(table_name)}**:"
        if table_name
        else "🎭 Seus personagens neste servidor:"
    )
    return title + "\n" + "\n".join(lines)


class _Target:
    """Dono dos personagens sobre quem o comando age."""

    def __init__(self, user_id: int, label: str | None) -> None:
        self.user_id = user_id
        self.label = label  # `None` = o próprio usuário; senão, a menção do jogador

    @property
    def is_self(self) -> bool:
        return self.label is None


class CharactersCog(commands.Cog):
    def __init__(
        self, characters: CharacterRepository, service: SceneService | None = None
    ) -> None:
        self.characters = characters
        # Para a mesa do chat (nome no `/listar`) e a conferência de Mestre (v4.2). Sem
        # serviço, só *Gerenciar Mensagens* vale como mestre.
        self.service = service

    async def cog_app_command_error(
        self, interaction: Interaction, error: app_commands.AppCommandError
    ) -> None:
        log.exception("Erro num comando de personagens.", exc_info=error)
        try:
            await _reply(interaction, "⚠️ Algo deu errado ao executar o comando. Tente de novo.")
        except discord.HTTPException:
            log.warning("Não consegui avisar o usuário sobre o erro.", exc_info=True)

    async def _is_channel_gm(self, interaction: Interaction) -> bool:
        channel_id = interaction.channel_id
        if interaction.permissions.manage_messages:
            return True
        if self.service is None or channel_id is None:
            return False
        return await self.service.is_channel_gm(
            channel_id, interaction.user.id, interaction.permissions
        )

    async def _resolve_target(
        self, interaction: Interaction, jogador: discord.Member | None
    ) -> _Target | None:
        """Sem `jogador` (ou ele mesmo): quem usou o comando, sem conferir nada. Outra pessoa:
        exige Mestre do canal. Bot → erro. Devolve `None` depois de já ter respondido."""
        if jogador is None or jogador.id == interaction.user.id:
            return _Target(interaction.user.id, None)
        if jogador.bot:
            await _reply(interaction, MSG_BOT_TARGET)
            return None
        if not await self._is_channel_gm(interaction):
            await _reply(interaction, MSG_OTHER_NEEDS_GM)
            return None
        return _Target(jogador.id, jogador.mention)

    @app_commands.command(
        name="vincular",
        description="Vincula mais um personagem a você (ou, se for o mestre, a um jogador).",
    )
    @app_commands.describe(
        nome="Nome do personagem",
        jogador="(Mestre) Jogador que recebe o personagem; vazio = você",
    )
    @app_commands.guild_only()
    async def vincular(
        self,
        interaction: Interaction,
        nome: app_commands.Range[str, 1, MAX_NAME_LENGTH],
        jogador: discord.Member | None = None,
    ) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        name = normalize_name(nome)
        if not 1 <= len(name) <= MAX_NAME_LENGTH:
            await _reply(interaction, f"O nome precisa ter de 1 a {MAX_NAME_LENGTH} caracteres.")
            return
        target = await self._resolve_target(interaction, jogador)
        if target is None:
            return
        owned = await self.characters.list_by_owner(guild_id, target.user_id)
        key = name.casefold()
        existing = next((c for c in owned if c.name.strip().casefold() == key), None)
        whose = "Você já tem" if target.is_self else f"{target.label} já tem"
        if existing is not None:
            text = f"{whose} **{_escape(existing.name)}** vinculado: nada mudou."
            if existing.name != name:
                # v4.3: grafia diferente da gravada → aponta o `/editar`.
                text += " Para mudar o nome, use `/editar`."
            await _reply(interaction, text)
            return
        if len(owned) >= MAX_CHARACTERS_PER_USER:
            await _reply(
                interaction,
                f"❌ {whose} {MAX_CHARACTERS_PER_USER} personagens vinculados neste servidor. "
                "Use `/desvincular` para liberar espaço.",
            )
            return
        character = await self.characters.link(
            Character(guild_id=guild_id, owner_user_id=target.user_id, name=name)
        )
        if target.is_self:
            text = (
                f"✅ Personagem vinculado: **{_escape(character.name)}**. Com a entrada da "
                "`/ordem` aberta, role os dados no chat para entrar."
            )
        else:
            text = f"✅ Personagem vinculado a {target.label}: **{_escape(character.name)}**."
        await _reply(interaction, text)

    @app_commands.command(
        name="desvincular",
        description="Remove um dos seus personagens (ou, se for o mestre, de um jogador).",
    )
    @app_commands.describe(jogador="(Mestre) Jogador dono do personagem; vazio = você")
    @app_commands.guild_only()
    async def desvincular(
        self, interaction: Interaction, jogador: discord.Member | None = None
    ) -> None:
        guild_id = interaction.guild_id
        if guild_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        target = await self._resolve_target(interaction, jogador)
        if target is None:
            return
        owned = await self.characters.list_by_owner(guild_id, target.user_id)
        if not owned:
            await _reply(
                interaction,
                "Você não tem nenhum personagem vinculado."
                if target.is_self
                else f"{target.label} não tem nenhum personagem vinculado.",
            )
            return
        await _reply(
            interaction,
            "Qual personagem você quer desvincular?"
            if target.is_self
            else f"Qual personagem de {target.label} você quer desvincular?",
            ttl=LIST_TTL,
            view=UnlinkView(
                self.characters,
                guild_id=guild_id,
                user_id=target.user_id,
                owned=owned,
                owner_label=target.label,
            ),
        )

    @app_commands.command(name="listar", description="Lista os seus personagens vinculados.")
    @app_commands.guild_only()
    async def listar(self, interaction: Interaction) -> None:
        guild_id = interaction.guild_id
        channel_id = interaction.channel_id
        if guild_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        # `⭐` = principal DESTE chat (v4.2).
        owned = await self.characters.list_by_owner(
            guild_id, interaction.user.id, channel_id=channel_id
        )
        if not owned:
            await _reply(
                interaction,
                "Você não tem nenhum personagem vinculado. Use `/vincular nome` para criar um.",
            )
            return
        table_name = ""
        if self.service is not None and channel_id is not None:
            table = await self.service.get_table(channel_id)
            table_name = table.name if table is not None else ""
        await _reply(
            interaction, format_character_list(owned, table_name=table_name), ttl=LIST_TTL
        )

    @app_commands.command(
        name="principal",
        description="Escolhe o personagem que entra na ordem sem perguntar, neste chat.",
    )
    @app_commands.describe(jogador="(Mestre) Jogador dono dos personagens; vazio = você")
    @app_commands.guild_only()
    async def principal(
        self, interaction: Interaction, jogador: discord.Member | None = None
    ) -> None:
        guild_id = interaction.guild_id
        channel_id = interaction.channel_id
        if guild_id is None or channel_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        target = await self._resolve_target(interaction, jogador)
        if target is None:
            return
        owned = await self.characters.list_by_owner(
            guild_id, target.user_id, channel_id=channel_id
        )
        if not owned:
            await _reply(
                interaction,
                "Você não tem nenhum personagem vinculado. Use `/vincular nome` para criar um."
                if target.is_self
                else f"{target.label} não tem nenhum personagem vinculado.",
            )
            return
        question = (
            "Qual personagem entra na ordem quando você rolar neste chat, sem o bot perguntar?"
            if target.is_self
            else f"Qual personagem de {target.label} entra na ordem neste chat, sem pergunta?"
        )
        await _reply(
            interaction,
            question,
            ttl=LIST_TTL,
            view=DefaultCharacterView(
                self.characters,
                guild_id=guild_id,
                user_id=target.user_id,
                owned=owned,
                channel_id=channel_id,
                owner_label=target.label,
            ),
        )

    @app_commands.command(
        name="editar",
        description="Muda o nome de um dos seus personagens (ou, se for o mestre, de um jogador).",
    )
    @app_commands.describe(jogador="(Mestre) Jogador dono do personagem; vazio = você")
    @app_commands.guild_only()
    async def editar(self, interaction: Interaction, jogador: discord.Member | None = None) -> None:
        """v4.3: select dos personagens do alvo → modal com o nome atual → renomeia."""
        guild_id = interaction.guild_id
        if guild_id is None:
            await _reply(interaction, MSG_GUILD_ONLY)
            return
        target = await self._resolve_target(interaction, jogador)
        if target is None:
            return
        owned = await self.characters.list_by_owner(guild_id, target.user_id)
        if not owned:
            await _reply(
                interaction,
                "Você não tem nenhum personagem vinculado."
                if target.is_self
                else f"{target.label} não tem nenhum personagem vinculado.",
            )
            return
        await _reply(
            interaction,
            "Qual personagem você quer editar?"
            if target.is_self
            else f"Qual personagem de {target.label} você quer editar?",
            ttl=LIST_TTL,
            view=EditCharacterView(
                self.characters,
                guild_id=guild_id,
                user_id=target.user_id,
                owned=owned,
                owner_label=target.label,
                service=self.service,
            ),
        )
