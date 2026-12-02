"""Mensagens do ``/vincular`` (contrato v4.3, seção 0.3.6): dica do ``/editar``.

Chama o callback do comando (``Command.callback``) com uma interação falsa e o repositório
SQLite em ``":memory:"``. Nada de Discord de verdade.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
import pytest_asyncio

from bot.cogs.characters import CharactersCog
from bot.domain.models import Character
from bot.repositories.sqlite import SqliteCharacterRepository, SqliteDatabase
from bot.ui.views import cancel_background_tasks

GUILD = 1
USER = 10
TIP = "Para mudar o nome, use `/editar`."


@pytest_asyncio.fixture
async def repo() -> AsyncIterator[SqliteCharacterRepository]:
    db = await SqliteDatabase.connect(":memory:")
    try:
        yield SqliteCharacterRepository(db)
    finally:
        cancel_background_tasks()
        await db.close()


def make_interaction(user_id: int = USER, *, manage_messages: bool = False) -> MagicMock:
    interaction = MagicMock()
    interaction.guild_id = GUILD
    interaction.channel_id = 500
    interaction.user.id = user_id
    interaction.permissions = discord.Permissions(manage_messages=manage_messages)
    interaction.response.is_done.return_value = False
    interaction.response.send_message = AsyncMock()
    interaction.delete_original_response = AsyncMock()
    interaction.followup.send = AsyncMock()
    return interaction


def reply_of(interaction: MagicMock) -> str:
    call = interaction.response.send_message.await_args
    assert call is not None
    return call.args[0] if call.args else call.kwargs["content"]


async def run_vincular(
    repo: SqliteCharacterRepository,
    name: str,
    *,
    interaction: MagicMock | None = None,
    member: discord.Member | MagicMock | None = None,
) -> str:
    interaction = interaction if interaction is not None else make_interaction()
    cog = CharactersCog(repo)
    await cog.vincular.callback(cog, interaction, name, member)  # type: ignore[call-arg, arg-type]
    return reply_of(interaction)


def make_member(user_id: int = 20) -> MagicMock:
    member = MagicMock()
    member.id = user_id
    member.bot = False
    member.mention = f"<@{user_id}>"
    return member


async def test_different_spelling_gets_the_tip(repo: SqliteCharacterRepository) -> None:
    await repo.link(Character(guild_id=GUILD, owner_user_id=USER, name="ethan"))
    text = await run_vincular(repo, "Ethan")
    assert text.startswith("Você já tem **ethan** vinculado: nada mudou.")
    assert re.search(r"nada mudou\.\s+" + re.escape(TIP), text)
    assert text.rstrip().endswith(TIP)


async def test_different_spelling_nothing_is_created_or_renamed(
    repo: SqliteCharacterRepository,
) -> None:
    await repo.link(Character(guild_id=GUILD, owner_user_id=USER, name="ethan"))
    await run_vincular(repo, "ETHAN")
    assert [c.name for c in await repo.list_by_owner(GUILD, USER)] == ["ethan"]


async def test_identical_spelling_has_no_tip(repo: SqliteCharacterRepository) -> None:
    await repo.link(Character(guild_id=GUILD, owner_user_id=USER, name="Ethan"))
    text = await run_vincular(repo, "Ethan")
    assert text == "Você já tem **Ethan** vinculado: nada mudou."
    assert "/editar" not in text


async def test_identical_spelling_after_normalizing_has_no_tip(
    repo: SqliteCharacterRepository,
) -> None:
    await repo.link(Character(guild_id=GUILD, owner_user_id=USER, name="Ethan da Silva"))
    text = await run_vincular(repo, "  Ethan    da  Silva ")
    assert text == "Você já tem **Ethan da Silva** vinculado: nada mudou."


async def test_tip_with_another_player_uses_the_mention(repo: SqliteCharacterRepository) -> None:
    await repo.link(Character(guild_id=GUILD, owner_user_id=20, name="ethan"))
    text = await run_vincular(
        repo,
        "Ethan",
        interaction=make_interaction(manage_messages=True),
        member=make_member(20),
    )
    assert text.startswith("<@20> já tem **ethan** vinculado: nada mudou.")
    assert text.rstrip().endswith(TIP)


async def test_identical_spelling_with_another_player_has_no_tip(
    repo: SqliteCharacterRepository,
) -> None:
    await repo.link(Character(guild_id=GUILD, owner_user_id=20, name="Ethan"))
    text = await run_vincular(
        repo,
        "Ethan",
        interaction=make_interaction(manage_messages=True),
        member=make_member(20),
    )
    assert text == "<@20> já tem **Ethan** vinculado: nada mudou."


async def test_new_character_message_has_no_tip(repo: SqliteCharacterRepository) -> None:
    text = await run_vincular(repo, "Ethan")
    assert text.startswith("✅ Personagem vinculado: **Ethan**.")
    assert "/editar" not in text
