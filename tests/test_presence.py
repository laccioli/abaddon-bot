"""Status do perfil do bot: comando de entrada e versão."""

import re

import discord

import bot
from bot.client import RpgBot, build_activity
from bot.config import Settings


def test_version_is_a_dotted_number() -> None:
    assert re.fullmatch(r"\d+(\.\d+)+", bot.__version__)


def test_version_is_4_3() -> None:
    assert bot.__version__ == "4.3"


def test_activity_shows_entry_command_and_version() -> None:
    activity = build_activity()
    assert isinstance(activity, discord.CustomActivity)
    assert activity.name == f"/ordem | v{bot.__version__}"
    # É o texto que o Discord mostra no perfil (campo `state` do status personalizado).
    assert activity.to_dict()["state"] == f"/ordem | v{bot.__version__}"


def test_bot_starts_with_the_activity() -> None:
    client = RpgBot(Settings(discord_token="token-de-teste"))  # type: ignore[arg-type]
    assert client.activity == build_activity()
