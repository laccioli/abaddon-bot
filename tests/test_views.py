"""Estrutura da view persistente do painel (contrato v4.2, seções 6.1 e 6.4) e, na v4.3, as
funções puras, a view e o modal do ``/editar`` (contrato 0.3).

A ``View`` do discord.py precisa de um loop rodando para ser criada: todos os testes que a
instanciam são ``async``. Nada de rede nem de Discord: o serviço é um objeto falso.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
import pytest_asyncio

import bot.cogs.characters as characters_cog
from bot.domain.models import MAX_NAME_LENGTH, Character
from bot.ui.views import (
    END_ID,
    EPHEMERAL_TIMEOUT,
    EPHEMERAL_TTL,
    EditCharacterView,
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
    RenameModal,
    TrackerView,
    cancel_background_tasks,
    normalize_name,
    rename_confirmation,
    rename_problem,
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


# --------------------------------------------------------------------------- #
# v4.3 (contrato 0.3): /editar. Funções puras
# --------------------------------------------------------------------------- #

NOT_LINKED = "Esse personagem não está mais vinculado."


def chars(*names: str, owner: int = 10, guild: int = 1) -> list[Character]:
    """Personagens com ids 1, 2, 3... na ordem dos nomes."""
    return [
        Character(id=index, guild_id=guild, owner_user_id=owner, name=name)
        for index, name in enumerate(names, start=1)
    ]


def esc(text: str) -> str:
    return discord.utils.escape_markdown(text)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Ethan", "Ethan"),
        ("  Ethan  ", "Ethan"),
        ("Ethan   da    Silva", "Ethan da Silva"),
        ("\tEthan\n Silva \n", "Ethan Silva"),
        ("", ""),
        ("   ", ""),
    ],
)
def test_normalize_name(raw: str, expected: str) -> None:
    assert normalize_name(raw) == expected


def test_normalize_name_is_the_same_object_in_the_cog() -> None:
    assert characters_cog.normalize_name is normalize_name


def test_rename_problem_character_not_in_owned_comes_first() -> None:
    owned = chars("Ethan", "Bruna")
    assert rename_problem(owned, 99, "Qualquer") == NOT_LINKED
    # Vem antes de qualquer outra regra (nome vazio, longo, igual a outro).
    assert rename_problem(owned, 99, "") == NOT_LINKED
    assert rename_problem(owned, 99, "x" * (MAX_NAME_LENGTH + 1)) == NOT_LINKED
    assert rename_problem(owned, 99, "Bruna") == NOT_LINKED
    assert rename_problem([], 1, "Ethan") == NOT_LINKED


def test_rename_problem_not_in_owned_ignores_owner_label() -> None:
    assert rename_problem(chars("Ethan"), 5, "Novo", owner_label="<@7>") == NOT_LINKED


@pytest.mark.parametrize("name", ["", "x" * (MAX_NAME_LENGTH + 1), "x" * 500])
def test_rename_problem_length_out_of_range(name: str) -> None:
    expected = f"O nome precisa ter de 1 a {MAX_NAME_LENGTH} caracteres."
    assert expected == "O nome precisa ter de 1 a 80 caracteres."
    assert rename_problem(chars("Ethan", "Bruna"), 1, name) == expected
    assert rename_problem(chars("Ethan", "Bruna"), 1, name, owner_label="<@7>") == expected


@pytest.mark.parametrize("name", ["x", "x" * MAX_NAME_LENGTH])
def test_rename_problem_length_limits_are_accepted(name: str) -> None:
    assert rename_problem(chars("Ethan", "Bruna"), 1, name) is None


def test_rename_problem_identical_to_the_current_name() -> None:
    owned = chars("Ethan", "Bruna")
    assert rename_problem(owned, 1, "Ethan") == "O nome já é **Ethan**: nada mudou."
    assert rename_problem(owned, 2, "Bruna") == "O nome já é **Bruna**: nada mudou."


def test_rename_problem_identical_with_owner_label_has_the_same_text() -> None:
    owned = chars("Ethan", "Bruna")
    assert (
        rename_problem(owned, 1, "Ethan", owner_label="<@7>")
        == "O nome já é **Ethan**: nada mudou."
    )


def test_rename_problem_identical_escapes_markdown() -> None:
    owned = chars("_Zed_*", "Bruna")
    message = rename_problem(owned, 1, "_Zed_*")
    assert message == f"O nome já é **{esc('_Zed_*')}**: nada mudou."
    assert "\\_" in message


def test_rename_problem_only_the_case_of_the_own_name_returns_none() -> None:
    owned = chars("ethan", "Bruna")
    assert rename_problem(owned, 1, "Ethan") is None
    assert rename_problem(owned, 1, "ETHAN", owner_label="<@7>") is None


def test_rename_problem_duplicate_of_another_character() -> None:
    owned = chars("Ethan", "Bruna")
    assert rename_problem(owned, 1, "Bruna") == "❌ Você já tem outro personagem chamado **Bruna**."
    assert rename_problem(owned, 1, "bruna") == "❌ Você já tem outro personagem chamado **Bruna**."
    assert rename_problem(owned, 2, "ETHAN") == "❌ Você já tem outro personagem chamado **Ethan**."


def test_rename_problem_duplicate_names_the_stored_spelling_of_the_other() -> None:
    owned = chars("Ethan", "BrUnA")
    message = rename_problem(owned, 1, "bruna")
    assert message == "❌ Você já tem outro personagem chamado **BrUnA**."


def test_rename_problem_duplicate_with_owner_label() -> None:
    owned = chars("Ethan", "Bruna")
    assert (
        rename_problem(owned, 1, "bruna", owner_label="<@7>")
        == "❌ <@7> já tem outro personagem chamado **Bruna**."
    )


def test_rename_problem_duplicate_escapes_markdown() -> None:
    owned = chars("Ethan", "b_c_*")
    message = rename_problem(owned, 1, "B_C_*")
    assert message == f"❌ Você já tem outro personagem chamado **{esc('b_c_*')}**."
    assert "\\_" in message


def test_rename_problem_identical_comes_before_duplicate() -> None:
    # Dois personagens com o mesmo nome por casefold (não deveria existir no banco, mas a função
    # é pura): o nome idêntico ao atual vence a regra do duplicado.
    owned = chars("Ethan", "ethan")
    assert rename_problem(owned, 1, "Ethan") == "O nome já é **Ethan**: nada mudou."


def test_rename_problem_does_not_compare_with_itself_by_casefold() -> None:
    owned = chars("Ethan")
    assert rename_problem(owned, 1, "eTHAN") is None


def test_rename_problem_free_name_returns_none() -> None:
    owned = chars("Ethan", "Bruna")
    assert rename_problem(owned, 1, "Carla") is None
    assert rename_problem(owned, 1, "Carla", owner_label="<@7>") is None


def test_rename_confirmation_without_owner_label() -> None:
    assert rename_confirmation("ethan", "Ethan") == "✏️ **ethan** agora se chama **Ethan**."


def test_rename_confirmation_with_owner_label() -> None:
    assert (
        rename_confirmation("ethan", "Ethan", owner_label="<@7>")
        == "✏️ Personagem de <@7>: **ethan** agora se chama **Ethan**."
    )


def test_rename_confirmation_escapes_markdown() -> None:
    text = rename_confirmation("a*b", "c_d_")
    assert text == f"✏️ **{esc('a*b')}** agora se chama **{esc('c_d_')}**."
    assert "\\*" in text and "\\_" in text
    text = rename_confirmation("a*b", "c_d_", owner_label="<@7>")
    assert text == f"✏️ Personagem de <@7>: **{esc('a*b')}** agora se chama **{esc('c_d_')}**."


# --------------------------------------------------------------------------- #
# v4.3: EditCharacterView
# --------------------------------------------------------------------------- #


class FakeRepo:
    """Repositório falso do /editar: ``list_by_owner`` e ``rename`` gravam o que receberam."""

    def __init__(self, owned: list[Character], rename_result: bool = True) -> None:
        self.owned = list(owned)
        self.rename_result = rename_result
        self.listed: list[tuple[int, int]] = []
        self.renames: list[tuple[int, int, int, str]] = []

    async def list_by_owner(
        self, guild_id: int, user_id: int, *, channel_id: int | None = None
    ) -> list[Character]:
        self.listed.append((guild_id, user_id))
        return list(self.owned)

    async def rename(self, guild_id: int, user_id: int, character_id: int, name: str) -> bool:
        self.renames.append((guild_id, user_id, character_id, name))
        return self.rename_result


class FakeRenameService:
    def __init__(self, changed: int = 1) -> None:
        self.calls: list[tuple[int, int, str]] = []
        self.changed = changed

    async def rename_character(self, guild_id: int, character_id: int, name: str) -> int:
        self.calls.append((guild_id, character_id, name))
        return self.changed


def make_interaction() -> MagicMock:
    interaction = MagicMock()
    interaction.response.is_done.return_value = False
    interaction.response.send_message = AsyncMock()
    interaction.response.send_modal = AsyncMock()
    interaction.response.edit_message = AsyncMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    interaction.delete_original_response = AsyncMock()
    return interaction


def shown_texts(interaction: MagicMock) -> list[str]:
    """Todo texto mostrado ao usuário por qualquer via de resposta."""
    texts: list[str] = []
    for mock in (
        interaction.response.send_message,
        interaction.response.edit_message,
        interaction.followup.send,
    ):
        for call in mock.await_args_list:
            content = call.kwargs.get("content", call.args[0] if call.args else None)
            if isinstance(content, str):
                texts.append(content)
    return texts


@pytest_asyncio.fixture(autouse=True)
async def _cancel_background() -> AsyncIterator[None]:
    """As respostas efêmeras agendam a própria exclusão (``sleep``): cancela no fim."""
    yield
    cancel_background_tasks()


def make_edit_view(owned: list[Character], **kwargs) -> EditCharacterView:  # type: ignore[no-untyped-def]
    return EditCharacterView(
        FakeRepo(owned),  # type: ignore[arg-type]
        guild_id=1,
        user_id=10,
        owned=owned,
        **kwargs,
    )


async def test_edit_view_is_a_view_with_a_single_select() -> None:
    view = make_edit_view(chars("Ethan", "Bruna"))
    assert isinstance(view, discord.ui.View)
    assert isinstance(view.select, discord.ui.Select)
    assert view.children == [view.select]


async def test_edit_view_select_has_one_option_per_character() -> None:
    owned = chars("Ethan", "Bruna", "Carla")
    view = make_edit_view(owned)
    assert [(o.label, o.value) for o in view.select.options] == [
        ("1. Ethan", "1"),
        ("2. Bruna", "2"),
        ("3. Carla", "3"),
    ]


async def test_edit_view_option_values_are_the_character_ids() -> None:
    owned = [
        Character(id=42, guild_id=1, owner_user_id=10, name="Ethan"),
        Character(id=7, guild_id=1, owner_user_id=10, name="Bruna"),
    ]
    view = make_edit_view(owned)
    assert [(o.label, o.value) for o in view.select.options] == [
        ("1. Ethan", "42"),
        ("2. Bruna", "7"),
    ]


async def test_edit_view_with_a_single_character_still_has_the_select() -> None:
    view = make_edit_view(chars("Ethan"))
    assert [(o.label, o.value) for o in view.select.options] == [("1. Ethan", "1")]


async def test_edit_view_placeholder() -> None:
    assert make_edit_view(chars("Ethan")).select.placeholder == "Personagem para editar…"


async def test_edit_view_select_takes_exactly_one_value() -> None:
    select = make_edit_view(chars("Ethan", "Bruna")).select
    assert (select.min_values, select.max_values) == (1, 1)


async def test_edit_view_has_at_most_25_options() -> None:
    owned = chars(*[f"Personagem {n}" for n in range(1, 31)])
    view = make_edit_view(owned)
    assert len(view.select.options) == 25
    assert view.select.options[0].label == "1. Personagem 1"
    assert view.select.options[-1].label == "25. Personagem 25"


async def test_edit_view_timeout_is_the_ephemeral_timeout() -> None:
    assert make_edit_view(chars("Ethan")).timeout == EPHEMERAL_TIMEOUT


async def test_edit_view_accepts_owner_label_and_service() -> None:
    view = make_edit_view(chars("Ethan"), owner_label="<@7>", service=FakeRenameService())
    assert len(view.select.options) == 1


async def test_edit_view_select_opens_the_rename_modal() -> None:
    owned = chars("Ethan", "Bruna")
    view = make_edit_view(owned)
    view.select._values = ["2"]  # o que o Discord entrega ao escolher a opção
    interaction = make_interaction()
    await view.select.callback(interaction)  # type: ignore[call-arg, arg-type]
    interaction.response.send_modal.assert_awaited_once()
    modal = interaction.response.send_modal.await_args.args[0]
    assert isinstance(modal, RenameModal)
    assert modal.name_input.default == "Bruna"
    assert modal.title == "Editar personagem"
    interaction.response.send_message.assert_not_awaited()


# --------------------------------------------------------------------------- #
# v4.3: RenameModal (estrutura)
# --------------------------------------------------------------------------- #


def make_modal(
    owned: list[Character],
    character_id: int = 1,
    *,
    repo: FakeRepo | None = None,
    service: FakeRenameService | None = None,
    owner_label: str | None = None,
) -> tuple[RenameModal, FakeRepo]:
    repo = repo if repo is not None else FakeRepo(owned)
    character = next(c for c in owned if c.id == character_id)
    modal = RenameModal(
        repo,  # type: ignore[arg-type]
        guild_id=1,
        user_id=10,
        character=character,
        owned=owned,
        owner_label=owner_label,
        service=service,  # type: ignore[arg-type]
    )
    return modal, repo


def submit_value(modal: RenameModal, text: str) -> None:
    """Simula o que o Discord entrega no envio: o texto digitado no campo."""
    modal.name_input._value = text


async def test_rename_modal_title() -> None:
    modal, _ = make_modal(chars("Ethan"))
    assert isinstance(modal, discord.ui.Modal)
    assert modal.title == "Editar personagem"


async def test_rename_modal_name_input() -> None:
    modal, _ = make_modal(chars("Ethan", "Bruna"), 2)
    field = modal.name_input
    assert isinstance(field, discord.ui.TextInput)
    assert field.default == "Bruna"
    assert field.max_length == MAX_NAME_LENGTH
    assert field.min_length == 1
    assert field.required is True
    # O campo vai dentro de um `Label`, como nos outros modais do bot.
    (wrapper,) = modal.children
    assert isinstance(wrapper, discord.ui.Label)
    assert wrapper.text == "Novo nome"
    assert wrapper.component is field


# --------------------------------------------------------------------------- #
# v4.3: envio do modal (0.3.3)
# --------------------------------------------------------------------------- #


async def test_submit_success_renames_with_the_normalized_name() -> None:
    modal, repo = make_modal(chars("ethan", "Bruna"))
    submit_value(modal, "   Ethan    da   Silva ")
    interaction = make_interaction()
    await modal.on_submit(interaction)
    assert repo.renames == [(1, 10, 1, "Ethan da Silva")]
    assert shown_texts(interaction) == [rename_confirmation("ethan", "Ethan da Silva")]


async def test_submit_success_confirmation_edits_the_select_message() -> None:
    modal, repo = make_modal(chars("ethan"))
    submit_value(modal, "Ethan")
    interaction = make_interaction()
    await modal.on_submit(interaction)
    interaction.response.edit_message.assert_awaited_once()
    assert interaction.response.edit_message.await_args.kwargs.get("view") is None
    assert interaction.response.edit_message.await_args.kwargs["content"] == (
        "✏️ **ethan** agora se chama **Ethan**."
    )
    assert repo.renames == [(1, 10, 1, "Ethan")]


async def test_submit_success_with_owner_label() -> None:
    modal, _ = make_modal(chars("ethan"), owner_label="<@7>")
    submit_value(modal, "Ethan")
    interaction = make_interaction()
    await modal.on_submit(interaction)
    assert shown_texts(interaction) == ["✏️ Personagem de <@7>: **ethan** agora se chama **Ethan**."]


async def test_submit_reloads_the_owned_list_from_the_repository() -> None:
    modal, repo = make_modal(chars("Ethan", "Bruna"))
    submit_value(modal, "Carla")
    await modal.on_submit(make_interaction())
    assert repo.listed == [(1, 10)]


async def test_submit_with_a_stale_list_uses_the_fresh_one() -> None:
    # A lista do select tinha só o Ethan; enquanto isso apareceu uma Bruna no banco.
    stale = chars("Ethan")
    repo = FakeRepo(chars("Ethan", "Bruna"))
    modal, _ = make_modal(stale, repo=repo)
    submit_value(modal, "bruna")
    interaction = make_interaction()
    await modal.on_submit(interaction)
    assert repo.renames == []
    assert shown_texts(interaction) == ["❌ Você já tem outro personagem chamado **Bruna**."]


async def test_submit_duplicate_does_not_rename() -> None:
    service = FakeRenameService()
    modal, repo = make_modal(chars("Ethan", "Bruna"), service=service)
    submit_value(modal, "BRUNA")
    interaction = make_interaction()
    await modal.on_submit(interaction)
    assert repo.renames == []
    assert service.calls == []
    assert shown_texts(interaction) == ["❌ Você já tem outro personagem chamado **Bruna**."]


async def test_submit_duplicate_with_owner_label() -> None:
    modal, repo = make_modal(chars("Ethan", "Bruna"), owner_label="<@7>")
    submit_value(modal, "bruna")
    interaction = make_interaction()
    await modal.on_submit(interaction)
    assert repo.renames == []
    assert shown_texts(interaction) == ["❌ <@7> já tem outro personagem chamado **Bruna**."]


async def test_submit_same_name_does_not_rename() -> None:
    service = FakeRenameService()
    modal, repo = make_modal(chars("Ethan"), service=service)
    submit_value(modal, "  Ethan ")  # igual depois de normalizar
    interaction = make_interaction()
    await modal.on_submit(interaction)
    assert repo.renames == []
    assert service.calls == []
    assert shown_texts(interaction) == ["O nome já é **Ethan**: nada mudou."]


@pytest.mark.parametrize("typed", ["", "   ", "\t \n"])
async def test_submit_empty_after_normalizing_does_not_rename(typed: str) -> None:
    service = FakeRenameService()
    modal, repo = make_modal(chars("Ethan"), service=service)
    submit_value(modal, typed)
    interaction = make_interaction()
    await modal.on_submit(interaction)
    assert repo.renames == []
    assert service.calls == []
    assert shown_texts(interaction) == [f"O nome precisa ter de 1 a {MAX_NAME_LENGTH} caracteres."]


async def test_submit_when_repository_says_false_reports_not_linked() -> None:
    service = FakeRenameService()
    repo = FakeRepo(chars("Ethan"), rename_result=False)
    modal, _ = make_modal(chars("Ethan"), repo=repo, service=service)
    submit_value(modal, "Novo")
    interaction = make_interaction()
    await modal.on_submit(interaction)
    assert repo.renames == [(1, 10, 1, "Novo")]
    assert service.calls == []
    assert shown_texts(interaction) == [NOT_LINKED]


async def test_submit_when_character_vanished_from_the_repository() -> None:
    service = FakeRenameService()
    repo = FakeRepo([])  # foi desvinculado depois de o select abrir
    modal, _ = make_modal(chars("Ethan"), repo=repo, service=service)
    submit_value(modal, "Novo")
    interaction = make_interaction()
    await modal.on_submit(interaction)
    assert repo.renames == []
    assert service.calls == []
    assert shown_texts(interaction) == [NOT_LINKED]


async def test_submit_calls_the_service_only_on_success() -> None:
    service = FakeRenameService()
    modal, repo = make_modal(chars("ethan", "Bruna"), service=service)
    submit_value(modal, "  Ethan  ")
    await modal.on_submit(make_interaction())
    assert repo.renames == [(1, 10, 1, "Ethan")]
    assert service.calls == [(1, 1, "Ethan")]


async def test_submit_service_receives_the_guild_and_character_id() -> None:
    owned = [
        Character(id=42, guild_id=1, owner_user_id=10, name="Ethan"),
        Character(id=43, guild_id=1, owner_user_id=10, name="Bruna"),
    ]
    service = FakeRenameService()
    modal, _ = make_modal(owned, 43, service=service)
    submit_value(modal, "Carla")
    await modal.on_submit(make_interaction())
    assert service.calls == [(1, 43, "Carla")]


async def test_submit_without_service_does_not_break() -> None:
    modal, repo = make_modal(chars("ethan"), service=None)
    submit_value(modal, "Ethan")
    interaction = make_interaction()
    await modal.on_submit(interaction)
    assert repo.renames == [(1, 10, 1, "Ethan")]
    assert shown_texts(interaction) == [rename_confirmation("ethan", "Ethan")]


async def test_submit_confirmation_escapes_markdown() -> None:
    modal, _ = make_modal(chars("a*b"))
    submit_value(modal, "c_d_")
    interaction = make_interaction()
    await modal.on_submit(interaction)
    assert shown_texts(interaction) == [rename_confirmation("a*b", "c_d_")]
