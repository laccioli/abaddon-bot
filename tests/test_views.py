"""Estrutura da view persistente do painel (contrato v4.2, seções 6.1 e 6.4).

A ``View`` do discord.py precisa de um loop rodando para ser criada: todos os testes que a
instanciam são ``async``. Nada de rede nem de Discord: o serviço é um objeto falso.
"""

from __future__ import annotations

import discord
import pytest

from bot.ui.views import (
    END_ID,
    EPHEMERAL_TTL,
    HINT_NO_CHARACTER,
    HINT_TTL,
    LIST_TTL,
    NEXT_ID,
    NPC_ID,
    POI_ID,
    PREV_ID,
    REOPEN_ID,
    START_ID,
    STATE_ID,
    TRACKER_BUTTONS,
    TRACKER_CUSTOM_IDS,
    TrackerView,
)

EXPECTED_BUTTONS = (
    ("⏪", "rpg:tracker:prev"),
    ("▶️", "rpg:tracker:start"),
    ("⏩", "rpg:tracker:next"),
    ("👤", "rpg:tracker:npc"),
    ("🩸", "rpg:tracker:state"),
    ("🔎", "rpg:tracker:poi"),
    ("➕", "rpg:tracker:reopen"),
    ("❌", "rpg:tracker:end"),
)
EXPECTED_ROWS = (0, 0, 0, 1, 1, 1, 1, 1)


class FakeService:
    """Serviço falso: a view só o guarda, sem I/O."""


def make_view() -> TrackerView:
    return TrackerView(FakeService())  # type: ignore[arg-type]


def buttons_of(view: TrackerView) -> list[discord.ui.Button]:  # type: ignore[type-arg]
    return [child for child in view.children if isinstance(child, discord.ui.Button)]


# --------------------------------------------------------------------------- #
# Constantes
# --------------------------------------------------------------------------- #


def test_custom_id_constants() -> None:
    assert START_ID == "rpg:tracker:start"
    assert NEXT_ID == "rpg:tracker:next"
    assert PREV_ID == "rpg:tracker:prev"
    assert NPC_ID == "rpg:tracker:npc"
    assert STATE_ID == "rpg:tracker:state"
    assert POI_ID == "rpg:tracker:poi"
    assert REOPEN_ID == "rpg:tracker:reopen"
    assert END_ID == "rpg:tracker:end"


def test_tracker_buttons_constant() -> None:
    assert tuple(TRACKER_BUTTONS) == EXPECTED_BUTTONS


def test_tracker_custom_ids_constant() -> None:
    assert isinstance(TRACKER_CUSTOM_IDS, frozenset)
    assert TRACKER_CUSTOM_IDS == frozenset(custom_id for _, custom_id in EXPECTED_BUTTONS)
    assert len(TRACKER_CUSTOM_IDS) == 8
    assert REOPEN_ID in TRACKER_CUSTOM_IDS


def test_custom_ids_are_unique_and_prefixed() -> None:
    ids = [custom_id for _, custom_id in TRACKER_BUTTONS]
    assert len(set(ids)) == 8
    assert all(custom_id.startswith("rpg:tracker:") for custom_id in ids)


def test_old_turn_buttons_are_gone() -> None:
    assert not any("back_turn" in custom_id or "pass_turn" in custom_id
                   for custom_id in TRACKER_CUSTOM_IDS)


# --------------------------------------------------------------------------- #
# TrackerView
# --------------------------------------------------------------------------- #


async def test_view_has_exactly_eight_buttons() -> None:
    view = make_view()
    assert len(view.children) == 8
    assert len(buttons_of(view)) == 8
    assert all(type(child) is discord.ui.Button for child in view.children)


async def test_buttons_are_in_the_order_of_tracker_buttons() -> None:
    view = make_view()
    pairs = [(str(button.emoji), button.custom_id) for button in buttons_of(view)]
    assert pairs == list(EXPECTED_BUTTONS)
    assert pairs == [(emoji, custom_id) for emoji, custom_id in TRACKER_BUTTONS]


async def test_all_buttons_are_grey() -> None:
    for button in buttons_of(make_view()):
        assert button.style == discord.ButtonStyle.secondary


async def test_no_button_has_a_label() -> None:
    for button in buttons_of(make_view()):
        assert button.label is None


async def test_every_button_has_an_emoji() -> None:
    for button, (emoji, _) in zip(buttons_of(make_view()), EXPECTED_BUTTONS, strict=True):
        assert button.emoji is not None
        assert str(button.emoji) == emoji


async def test_no_button_is_disabled() -> None:
    for button in buttons_of(make_view()):
        assert button.disabled is False


async def test_no_button_has_url() -> None:
    for button in buttons_of(make_view()):
        assert button.url is None


async def test_rows_are_three_then_five() -> None:
    rows = tuple(button.row for button in buttons_of(make_view()))
    assert rows == EXPECTED_ROWS


async def test_play_is_in_the_middle_of_the_first_row() -> None:
    first_row = [b for b in buttons_of(make_view()) if b.row == 0]
    assert [str(b.emoji) for b in first_row] == ["⏪", "▶️", "⏩"]
    assert [b.custom_id for b in first_row] == [PREV_ID, START_ID, NEXT_ID]
    assert first_row[1].custom_id == START_ID


async def test_second_row_has_npc_state_poi_reopen_end() -> None:
    second_row = [b for b in buttons_of(make_view()) if b.row == 1]
    assert [str(b.emoji) for b in second_row] == ["👤", "🩸", "🔎", "➕", "❌"]
    assert [b.custom_id for b in second_row] == [NPC_ID, STATE_ID, POI_ID, REOPEN_ID, END_ID]


async def test_reopen_button_is_right_before_end() -> None:
    buttons = buttons_of(make_view())
    assert buttons[-2].custom_id == REOPEN_ID
    assert str(buttons[-2].emoji) == "➕"
    assert buttons[-1].custom_id == END_ID
    assert str(buttons[-1].emoji) == "❌"


def test_tracker_buttons_order_and_rows_by_constant() -> None:
    assert [emoji for emoji, _ in TRACKER_BUTTONS] == [
        "⏪", "▶️", "⏩", "👤", "🩸", "🔎", "➕", "❌",
    ]
    assert [custom_id for _, custom_id in TRACKER_BUTTONS] == [
        PREV_ID, START_ID, NEXT_ID, NPC_ID, STATE_ID, POI_ID, REOPEN_ID, END_ID,
    ]


def test_ephemeral_ttls() -> None:
    assert EPHEMERAL_TTL == 8.0
    assert LIST_TTL == 60.0
    assert isinstance(EPHEMERAL_TTL, float)
    assert isinstance(LIST_TTL, float)
    assert LIST_TTL > EPHEMERAL_TTL


def test_hint_ttl() -> None:
    assert HINT_TTL == 12.0
    assert isinstance(HINT_TTL, float)


def test_hint_no_character_text() -> None:
    assert HINT_NO_CHARACTER == (
        "Dica: Está tentando entrar na iniciativa? "
        "Rode `/vincular [nome]` para adicionar um personagem."
    )


async def test_view_is_persistent() -> None:
    view = make_view()
    assert view.timeout is None
    assert view.is_persistent() is True


async def test_view_custom_ids_match_constant() -> None:
    view = make_view()
    assert {button.custom_id for button in buttons_of(view)} == set(TRACKER_CUSTOM_IDS)


async def test_view_is_a_discord_view() -> None:
    assert isinstance(make_view(), discord.ui.View)


async def test_views_are_independent_instances_with_same_layout() -> None:
    first, second = make_view(), make_view()
    assert first is not second
    assert [b.custom_id for b in buttons_of(first)] == [b.custom_id for b in buttons_of(second)]
    assert first.children[0] is not second.children[0]


async def test_view_structure_does_not_depend_on_the_service() -> None:
    view = TrackerView(object())  # type: ignore[arg-type]
    assert len(buttons_of(view)) == 8


@pytest.mark.parametrize(("emoji", "custom_id"), EXPECTED_BUTTONS)
async def test_each_button_individually(emoji: str, custom_id: str) -> None:
    matches = [b for b in buttons_of(make_view()) if b.custom_id == custom_id]
    assert len(matches) == 1
    button = matches[0]
    assert str(button.emoji) == emoji
    assert button.style == discord.ButtonStyle.secondary
    assert button.label is None
    assert button.disabled is False
