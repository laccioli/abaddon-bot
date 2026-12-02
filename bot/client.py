"""Classe do bot: monta as dependências, registra a view persistente e sincroniza comandos."""

import logging
from collections.abc import Iterable
from typing import Any

import discord
from discord.ext import commands

from bot import __version__
from bot.cogs.characters import CharactersCog
from bot.cogs.dice import DiceCog
from bot.cogs.order import OrderCog
from bot.config import Settings
from bot.repositories.sqlite import (
    SqliteCharacterRepository,
    SqliteDatabase,
    SqliteSessionRepository,
    SqliteTableRepository,
)
from bot.ui.tracker import SceneService
from bot.ui.views import cancel_background_tasks

log = logging.getLogger(__name__)


def build_intents() -> discord.Intents:
    intents = discord.Intents.default()
    # Necessário para a rolagem direta no chat e para contar caracteres no sticky tracker.
    intents.message_content = True
    return intents


def build_activity() -> discord.CustomActivity:
    """Status do perfil: o comando por onde se começa e a versão do bot."""
    return discord.CustomActivity(name=f"/ordem | v{__version__}")


async def clear_guild_command_copies(
    tree: discord.app_commands.CommandTree[Any], guilds: Iterable[discord.abc.Snowflake]
) -> int:
    """Apaga comandos registrados por servidor (sobra do antigo `DEV_GUILD_ID`).

    Com o registro global, uma cópia por servidor faria cada comando aparecer em dobro
    naquele servidor. A árvore não tem comando de servidor, então sincronizar o servidor
    envia a lista vazia e apaga as cópias. Só escreve onde há sobra; falha em um servidor
    é registrada e não impede os outros. Devolve em quantos servidores limpou.
    """
    cleaned = 0
    for guild in guilds:
        try:
            if not await tree.fetch_commands(guild=guild):
                continue
            await tree.sync(guild=guild)
        except discord.HTTPException:
            log.warning("Não consegui limpar os comandos do servidor %s.", guild.id, exc_info=True)
            continue
        cleaned += 1
        log.info("Cópias antigas dos comandos apagadas do servidor %s.", guild.id)
    return cleaned


class RpgBot(commands.Bot):
    def __init__(self, settings: Settings) -> None:
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=build_intents(),
            help_command=None,
            # Passado na criação: vale desde a conexão e volta sozinho a cada reconexão.
            activity=build_activity(),
        )
        self.settings = settings
        self.database: SqliteDatabase | None = None
        self.scene_service: SceneService | None = None
        self._guild_copies_checked = False

    async def setup_hook(self) -> None:
        database = await SqliteDatabase.connect(self.settings.database_path)
        self.database = database
        characters = SqliteCharacterRepository(database)
        sessions = SqliteSessionRepository(database)
        tables = SqliteTableRepository(database)

        service = SceneService(self, sessions, characters, tables)
        await service.load_active_channels()
        self.scene_service = service

        # View persistente com os oito botões: cliques em painéis já postados continuam
        # funcionando depois de um reinício (os ids antigos não mudaram; só entrou o ➕).
        self.add_view(service.make_view())

        await self.add_cog(DiceCog(service))
        await self.add_cog(CharactersCog(characters, service))
        await self.add_cog(OrderCog(service))

        # Registro sempre global: os comandos valem em todo servidor em que o bot entrar.
        synced = await self.tree.sync()
        log.info("%d comandos sincronizados globalmente.", len(synced))

    async def on_ready(self) -> None:
        log.info("Conectado como %s (id %s).", self.user, self.user.id if self.user else "?")
        if not self._guild_copies_checked:  # `on_ready` repete a cada reconexão
            self._guild_copies_checked = True
            await clear_guild_command_copies(self.tree, self.guilds)

    async def close(self) -> None:
        try:
            # Exclusões agendadas (efêmeras, painel antigo) não seguram o encerramento.
            cancel_background_tasks()
            await super().close()
        finally:
            if self.database is not None:
                await self.database.close()
                self.database = None
