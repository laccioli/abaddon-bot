"""Estrutura dos treze comandos de barra (contrato v4.3, seções 0.3, 6.1, 6.2, 6.3 e 6.6).

Lê ``Classe.__cog_app_commands__`` sem instanciar nenhuma cog e sem tocar no Discord. Também
confere, por leitura de texto dos ``.py`` de ``bot/``, que nenhum embed é usado.
"""

from __future__ import annotations

import re
from pathlib import Path

import discord
import pytest
from discord import app_commands

from bot.cogs.characters import CharactersCog
from bot.cogs.dice import DiceCog, roll_reply_mentions
from bot.cogs.order import OrderCog

BOT_DIR = Path(__file__).resolve().parent.parent / "bot"

COG_COMMANDS = {
    DiceCog: {"rolar"},
    CharactersCog: {"vincular", "desvincular", "listar", "principal", "editar"},
    OrderCog: {"ordem", "rerolar", "remover", "posicao", "modificar-dados", "mestre", "sair"},
}

# nome -> [(parâmetro, obrigatório)]
PARAMETERS = {
    "rolar": [("expressao", True)],
    "vincular": [("nome", True), ("jogador", False)],
    "desvincular": [("jogador", False)],
    "listar": [],
    "principal": [("jogador", False)],
    "editar": [("jogador", False)],
    "ordem": [("pois", False)],
    "rerolar": [("jogador", True)],
    "remover": [("personagem", True)],
    "posicao": [("personagem", True), ("nova_posicao", True)],
    "modificar-dados": [("personagem", True), ("valor", False)],
    "mestre": [("mesa", False), ("jogador", False)],
    "sair": [],
}

AUTOCOMPLETE_PARAMETERS = {
    ("remover", "personagem"),
    ("posicao", "personagem"),
    ("modificar-dados", "personagem"),
}

REMOVED_NAMES = {"iniciar", "encerrar", "adicionar", "mover"}


def commands_of(cog_class: type) -> list[app_commands.Command | app_commands.Group]:  # type: ignore[type-arg]
    return list(cog_class.__cog_app_commands__)  # type: ignore[attr-defined]


def all_commands() -> dict[str, app_commands.Command]:  # type: ignore[type-arg]
    found: dict[str, app_commands.Command] = {}  # type: ignore[type-arg]
    for cog_class in COG_COMMANDS:
        for command in commands_of(cog_class):
            found[command.name] = command  # type: ignore[assignment]
    return found


def param(command: app_commands.Command, name: str) -> app_commands.Parameter:  # type: ignore[type-arg]
    for parameter in command.parameters:
        if parameter.name == name:
            return parameter
    raise AssertionError(f"parâmetro {name!r} não existe em /{command.name}")


# --------------------------------------------------------------------------- #
# Os treze comandos
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(("cog_class", "expected"), list(COG_COMMANDS.items()))
def test_each_cog_declares_exactly_its_commands(cog_class: type, expected: set[str]) -> None:
    assert {command.name for command in commands_of(cog_class)} == expected


def test_there_are_exactly_thirteen_commands() -> None:
    names = [command.name for cog_class in COG_COMMANDS for command in commands_of(cog_class)]
    assert sorted(names) == sorted(
        [
            "rolar", "vincular", "desvincular", "listar", "principal", "editar",
            "ordem", "rerolar", "remover", "posicao", "modificar-dados", "mestre", "sair",
        ]
    )
    assert len(names) == len(set(names)) == 13


@pytest.mark.parametrize("name", ["modificar-dados", "mestre", "sair"])
def test_new_v42_commands_live_in_order_cog(name: str) -> None:
    command = all_commands()[name]
    assert command in commands_of(OrderCog)
    assert command.parent is None
    assert command.guild_only is True


def test_principal_lives_in_characters_cog_with_optional_player() -> None:
    command = all_commands()["principal"]
    assert command in commands_of(CharactersCog)
    assert command.parent is None
    assert [(p.name, p.required) for p in command.parameters] == [("jogador", False)]
    assert command.guild_only is True


def test_editar_lives_in_characters_cog_with_optional_player() -> None:
    command = all_commands()["editar"]
    assert command in commands_of(CharactersCog)
    assert isinstance(command, app_commands.Command)
    assert command.parent is None
    assert command.guild_only is True
    assert [(p.name, p.required) for p in command.parameters] == [("jogador", False)]
    assert param(command, "jogador").type == discord.AppCommandOptionType.user
    assert param(command, "jogador").autocomplete is False


def test_editar_descriptions() -> None:
    command = all_commands()["editar"]
    assert command.description == (
        "Muda o nome de um dos seus personagens (ou, se for o mestre, de um jogador)."
    )
    assert param(command, "jogador").description == (
        "(Mestre) Jogador dono do personagem; vazio = você"
    )


def test_editar_method_exists_in_the_cog() -> None:
    assert isinstance(CharactersCog.editar, app_commands.Command)


# --------------------------------------------------------------------------- #
# Menção na resposta da rolagem (v4.1, seção 6.1)
# --------------------------------------------------------------------------- #


def test_roll_reply_mentions_highlights_only_the_replied_user() -> None:
    mentions = roll_reply_mentions()
    assert isinstance(mentions, discord.AllowedMentions)
    assert mentions.replied_user is True
    assert mentions.everyone is False
    assert mentions.users is False
    assert mentions.roles is False


def test_roll_reply_mentions_returns_a_fresh_equivalent_object() -> None:
    first, second = roll_reply_mentions(), roll_reply_mentions()
    assert (first.replied_user, first.everyone, first.users, first.roles) == (
        second.replied_user, second.everyone, second.users, second.roles,
    )


def test_all_commands_are_top_level_commands_not_groups() -> None:
    for cog_class in COG_COMMANDS:
        for command in commands_of(cog_class):
            assert isinstance(command, app_commands.Command)
            assert not isinstance(command, app_commands.Group)
            assert command.parent is None


def test_no_command_is_a_subcommand() -> None:
    for command in all_commands().values():
        assert command.parent is None
        assert command.root_parent is None


def test_no_group_is_declared_in_any_cog() -> None:
    for cog_class in COG_COMMANDS:
        assert not any(isinstance(c, app_commands.Group) for c in commands_of(cog_class))
        for value in vars(cog_class).values():
            assert not isinstance(value, app_commands.Group)


def test_removed_subcommands_do_not_exist() -> None:
    names = set(all_commands())
    assert names.isdisjoint(REMOVED_NAMES)
    for cog_class in COG_COMMANDS:
        for command in commands_of(cog_class):
            assert command.name not in REMOVED_NAMES


def test_commands_are_guild_only() -> None:
    for name, command in all_commands().items():
        assert command.guild_only is True, f"/{name} deveria ser guild_only"


def test_commands_have_descriptions() -> None:
    for name, command in all_commands().items():
        assert command.description, f"/{name} sem descrição"
        assert command.description != "…"


# --------------------------------------------------------------------------- #
# Parâmetros
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(("name", "expected"), list(PARAMETERS.items()))
def test_parameter_names_and_required_flags(name: str, expected: list[tuple[str, bool]]) -> None:
    command = all_commands()[name]
    assert [(p.name, p.required) for p in command.parameters] == expected


@pytest.mark.parametrize("name", ["listar", "sair"])
def test_commands_without_parameters(name: str) -> None:
    assert all_commands()[name].parameters == []


def test_vincular_has_name_and_optional_player() -> None:
    command = all_commands()["vincular"]
    assert [p.name for p in command.parameters] == ["nome", "jogador"]
    for gone in ("cor", "avatar", "avatar_url", "color"):
        assert gone not in [p.name for p in command.parameters]
    assert param(command, "nome").type == discord.AppCommandOptionType.string
    assert param(command, "jogador").type == discord.AppCommandOptionType.user
    assert param(command, "jogador").required is False


@pytest.mark.parametrize("name", ["desvincular", "principal", "editar"])
def test_commands_with_only_an_optional_player(name: str) -> None:
    command = all_commands()[name]
    assert [p.name for p in command.parameters] == ["jogador"]
    assert param(command, "jogador").required is False
    assert param(command, "jogador").type == discord.AppCommandOptionType.user


def test_modificar_dados_parameters() -> None:
    command = all_commands()["modificar-dados"]
    character = param(command, "personagem")
    assert character.required is True
    assert character.type == discord.AppCommandOptionType.string
    assert character.autocomplete is True
    value = param(command, "valor")
    assert value.required is False
    assert value.type == discord.AppCommandOptionType.integer
    assert value.min_value == -999999
    assert value.max_value == 9999999


def test_mestre_parameters() -> None:
    command = all_commands()["mestre"]
    table = param(command, "mesa")
    assert table.required is False
    assert table.type == discord.AppCommandOptionType.string
    player = param(command, "jogador")
    assert player.required is False
    assert player.type == discord.AppCommandOptionType.user


def test_rolar_expression_is_a_string() -> None:
    assert param(all_commands()["rolar"], "expressao").type == discord.AppCommandOptionType.string


def test_ordem_pois_is_optional_string() -> None:
    parameter = param(all_commands()["ordem"], "pois")
    assert parameter.required is False
    assert parameter.type == discord.AppCommandOptionType.string


def test_rerolar_player_is_a_user() -> None:
    parameter = param(all_commands()["rerolar"], "jogador")
    assert parameter.required is True
    assert parameter.type == discord.AppCommandOptionType.user


def test_remover_character_is_a_string_with_autocomplete() -> None:
    parameter = param(all_commands()["remover"], "personagem")
    assert parameter.required is True
    assert parameter.type == discord.AppCommandOptionType.string
    assert parameter.autocomplete is True


def test_posicao_character_has_autocomplete() -> None:
    parameter = param(all_commands()["posicao"], "personagem")
    assert parameter.required is True
    assert parameter.type == discord.AppCommandOptionType.string
    assert parameter.autocomplete is True


def test_posicao_new_position_is_integer_with_minimum_one() -> None:
    parameter = param(all_commands()["posicao"], "nova_posicao")
    assert parameter.required is True
    assert parameter.type == discord.AppCommandOptionType.integer
    assert parameter.min_value == 1


def test_only_remover_posicao_and_modificar_dados_use_autocomplete() -> None:
    for name, command in all_commands().items():
        for parameter in command.parameters:
            if (name, parameter.name) in AUTOCOMPLETE_PARAMETERS:
                continue
            assert parameter.autocomplete is False, f"/{name} {parameter.name}"


# --------------------------------------------------------------------------- #
# Nenhum embed no código do bot
# --------------------------------------------------------------------------- #


def test_bot_package_exists() -> None:
    assert BOT_DIR.is_dir()
    assert list(BOT_DIR.rglob("*.py"))


def test_no_embed_is_constructed_anywhere_in_bot() -> None:
    offenders: list[str] = []
    for path in sorted(BOT_DIR.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for number, line in enumerate(text.splitlines(), start=1):
            if re.search(r"discord\.Embed\(", line):
                offenders.append(f"{path.relative_to(BOT_DIR.parent)}:{number}: {line.strip()}")
    assert offenders == []
