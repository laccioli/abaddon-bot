"""Registro global dos comandos e limpeza das cópias por servidor (antigo `DEV_GUILD_ID`)."""

from types import SimpleNamespace

import discord

from bot.client import clear_guild_command_copies
from bot.config import Settings


class FakeTree:
    """Árvore falsa: `leftovers` diz quantos comandos de servidor cada servidor ainda tem."""

    def __init__(self, leftovers: dict[int, int], failing: frozenset[int] = frozenset()) -> None:
        self.leftovers = leftovers
        self.failing = failing
        self.synced: list[int] = []

    async def fetch_commands(self, *, guild: SimpleNamespace) -> list[object]:
        if guild.id in self.failing:
            response = SimpleNamespace(status=403, reason="Forbidden")
            raise discord.Forbidden(response, "sem acesso")  # type: ignore[arg-type]
        return [object()] * self.leftovers.get(guild.id, 0)

    async def sync(self, *, guild: SimpleNamespace) -> list[object]:
        self.synced.append(guild.id)
        return []


def guilds(*ids: int) -> list[SimpleNamespace]:
    return [SimpleNamespace(id=guild_id) for guild_id in ids]


async def test_clears_only_guilds_that_still_have_copies() -> None:
    tree = FakeTree({1: 12, 2: 0, 3: 9})
    cleaned = await clear_guild_command_copies(tree, guilds(1, 2, 3))  # type: ignore[arg-type]
    assert cleaned == 2
    assert tree.synced == [1, 3]


async def test_nothing_to_clear_writes_nothing() -> None:
    tree = FakeTree({})
    assert await clear_guild_command_copies(tree, guilds(1, 2)) == 0  # type: ignore[arg-type]
    assert tree.synced == []


async def test_failure_in_one_guild_does_not_stop_the_others() -> None:
    tree = FakeTree({1: 3, 2: 3, 3: 3}, failing=frozenset({2}))
    cleaned = await clear_guild_command_copies(tree, guilds(1, 2, 3))  # type: ignore[arg-type]
    assert cleaned == 2
    assert tree.synced == [1, 3]


def test_settings_no_longer_has_a_test_guild() -> None:
    assert "dev_guild_id" not in Settings.model_fields


def test_old_env_line_is_ignored(monkeypatch, tmp_path) -> None:
    monkeypatch.chdir(tmp_path)  # sem `.env` por perto: só as variáveis abaixo contam
    monkeypatch.setenv("DISCORD_TOKEN", "token-de-teste")
    monkeypatch.setenv("DEV_GUILD_ID", "123456789")
    settings = Settings()
    assert not hasattr(settings, "dev_guild_id")
