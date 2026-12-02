"""Ponto de entrada: `python -m bot`."""

import logging
import sys

import discord
from pydantic import ValidationError

from bot.config import Settings


def load_settings() -> Settings | None:
    """Lê o `.env`; em caso de erro escreve uma mensagem em PT-BR e devolve `None`."""
    try:
        return Settings()  # type: ignore[call-arg]  # campos vêm do ambiente / .env
    except ValidationError as error:
        missing_token = any(
            item["type"] == "missing" and "discord_token" in item["loc"] for item in error.errors()
        )
        if missing_token:
            print(
                "Erro: DISCORD_TOKEN não foi definido. Copie `.env.example` para `.env` "
                "e preencha o token do bot.",
                file=sys.stderr,
            )
        else:
            fields = ", ".join(
                ".".join(str(part) for part in item["loc"]).upper() for item in error.errors()
            )
            print(f"Erro: configuração inválida no .env ({fields}).", file=sys.stderr)
        return None


def main() -> int:
    settings = load_settings()
    if settings is None:
        return 1

    from bot.client import RpgBot  # importa só depois de validar a configuração

    discord.utils.setup_logging(level=logging.INFO)
    bot = RpgBot(settings)
    try:
        bot.run(settings.discord_token.get_secret_value(), log_handler=None)
    except discord.LoginFailure:
        print("Erro: o DISCORD_TOKEN foi recusado pelo Discord (token inválido).", file=sys.stderr)
        return 1
    except discord.PrivilegedIntentsRequired:
        print(
            "Erro: ative a Message Content Intent no Developer Portal "
            "(Bot → Privileged Gateway Intents).",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
