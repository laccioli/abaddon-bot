"""``SceneService.rename_character`` (contrato v4.3, seção 0.3.5).

Usa o repositório SQLite em ``":memory:"`` e um cliente do Discord falso: o painel de cada ordem
é uma mensagem falsa cujo ``edit`` fica registrado. Nada de rede.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
import pytest_asyncio

from bot.domain.models import Participant, Scene, ScenePhase
from bot.repositories.sqlite import (
    SqliteCharacterRepository,
    SqliteDatabase,
    SqliteSessionRepository,
)
from bot.ui.tracker import SceneService


class FakeClient:
    """Só o que o painel usa: ``get_partial_messageable(...).get_partial_message(id).edit``."""

    def __init__(self) -> None:
        self.edits: dict[tuple[int, int], AsyncMock] = {}
        self.sent: list[tuple[int, str]] = []
        self.user = None

    def edit_mock(self, channel_id: int, message_id: int) -> AsyncMock:
        return self.edits.setdefault((channel_id, message_id), AsyncMock())

    def get_partial_messageable(self, channel_id: int, *, guild_id: int | None = None) -> MagicMock:
        channel = MagicMock()

        def partial_message(message_id: int) -> MagicMock:
            message = MagicMock()
            message.edit = self.edit_mock(channel_id, message_id)
            message.delete = AsyncMock()
            return message

        channel.get_partial_message.side_effect = partial_message
        sent = MagicMock()
        sent.id = 999
        channel.send = AsyncMock(return_value=sent)
        return channel


@pytest_asyncio.fixture
async def database() -> AsyncIterator[SqliteDatabase]:
    db = await SqliteDatabase.connect(":memory:")
    try:
        yield db
    finally:
        await db.close()


@pytest.fixture
def client() -> FakeClient:
    return FakeClient()


@pytest.fixture
def sessions(database: SqliteDatabase) -> SqliteSessionRepository:
    return SqliteSessionRepository(database)


@pytest.fixture
def service(
    client: FakeClient, sessions: SqliteSessionRepository, database: SqliteDatabase
) -> SceneService:
    return SceneService(
        client,  # type: ignore[arg-type]
        sessions,
        SqliteCharacterRepository(database),
    )


def row(name: str, character_id: int | None, user_id: int | None = 10, **kwargs) -> Participant:  # type: ignore[no-untyped-def]
    return Participant(name=name, character_id=character_id, user_id=user_id, **kwargs)


async def save_scene(
    sessions: SqliteSessionRepository,
    channel_id: int,
    participants: list[Participant],
    *,
    guild_id: int = 1,
    message_id: int | None = None,
    **kwargs,  # type: ignore[no-untyped-def]
) -> Scene:
    scene = Scene(
        guild_id=guild_id,
        channel_id=channel_id,
        gm_user_id=7,
        tracker_message_id=message_id if message_id is not None else channel_id * 10,
        participants=participants,
        **kwargs,
    )
    return await sessions.save(scene)


async def names(sessions: SqliteSessionRepository, channel_id: int) -> list[str]:
    scene = await sessions.get_by_channel(channel_id)
    assert scene is not None
    return [p.name for p in scene.participants]


async def test_renames_the_row_of_that_character(
    service: SceneService, sessions: SqliteSessionRepository
) -> None:
    await save_scene(sessions, 100, [row("ethan", 5), row("Bruna", 6, 11)])
    assert await service.rename_character(1, 5, "Ethan") == 1
    assert await names(sessions, 100) == ["Ethan", "Bruna"]


async def test_returns_zero_when_there_is_no_open_order(service: SceneService) -> None:
    assert await service.rename_character(1, 5, "Ethan") == 0


async def test_returns_zero_when_the_character_is_in_no_order(
    service: SceneService, sessions: SqliteSessionRepository, client: FakeClient
) -> None:
    await save_scene(sessions, 100, [row("Bruna", 6, 11)])
    assert await service.rename_character(1, 5, "Ethan") == 0
    assert await names(sessions, 100) == ["Bruna"]
    # Nenhuma ordem mudou: nenhum painel foi editado.
    assert all(mock.await_count == 0 for mock in client.edits.values())


async def test_renames_in_every_open_order_of_the_guild(
    service: SceneService, sessions: SqliteSessionRepository
) -> None:
    await save_scene(sessions, 100, [row("ethan", 5), row("Bruna", 6, 11)])
    await save_scene(sessions, 200, [row("Carla", 8, 12), row("ethan", 5)])
    await save_scene(sessions, 300, [row("Dora", 9, 13)])
    assert await service.rename_character(1, 5, "Ethan") == 2
    assert await names(sessions, 100) == ["Ethan", "Bruna"]
    assert await names(sessions, 200) == ["Carla", "Ethan"]
    assert await names(sessions, 300) == ["Dora"]


async def test_does_not_touch_orders_of_another_guild(
    service: SceneService, sessions: SqliteSessionRepository, client: FakeClient
) -> None:
    await save_scene(sessions, 100, [row("ethan", 5)], guild_id=1)
    await save_scene(sessions, 200, [row("ethan", 5)], guild_id=2)
    assert await service.rename_character(1, 5, "Ethan") == 1
    assert await names(sessions, 100) == ["Ethan"]
    assert await names(sessions, 200) == ["ethan"]
    assert client.edit_mock(200, 2000).await_count == 0


async def test_does_not_touch_npcs_or_other_characters(
    service: SceneService, sessions: SqliteSessionRepository
) -> None:
    await save_scene(
        sessions,
        100,
        [
            row("ethan", None, None),  # NPC com o mesmo nome do personagem
            row("ethan", 6, 11),  # outro personagem, mesmo nome
            row("ethan", 5),
            row("Bruna", 7, 12),
        ],
    )
    assert await service.rename_character(1, 5, "Ethan") == 1
    assert await names(sessions, 100) == ["ethan", "ethan", "Ethan", "Bruna"]


async def test_npc_rows_are_never_renamed(
    service: SceneService, sessions: SqliteSessionRepository
) -> None:
    await save_scene(sessions, 100, [row("Goblin", None, None), row("Orc", None, None)])
    assert await service.rename_character(1, 5, "Ethan") == 0
    assert await names(sessions, 100) == ["Goblin", "Orc"]


async def test_renames_every_row_of_the_same_character_in_one_order(
    service: SceneService, sessions: SqliteSessionRepository
) -> None:
    await save_scene(sessions, 100, [row("ethan", 5), row("ethan", 5)])
    assert await service.rename_character(1, 5, "Ethan") == 1  # conta ordens, não linhas
    assert await names(sessions, 100) == ["Ethan", "Ethan"]


async def test_keeps_everything_else_about_the_order(
    service: SceneService, sessions: SqliteSessionRepository
) -> None:
    await save_scene(
        sessions,
        100,
        [
            row("Aria", 4, 9, initiative=17, note="ferida"),
            row("ethan", 5, 10, initiative=20, note="ok", awaiting_roll_from=10),
            row("Goblin", None, None, initiative=3),
        ],
        phase=ScenePhase.ACTIVE,
        round_number=3,
        turn_index=1,
    )
    before = await sessions.get_by_channel(100)
    assert before is not None
    assert await service.rename_character(1, 5, "Ethan") == 1
    after = await sessions.get_by_channel(100)
    assert after is not None
    assert after.phase == ScenePhase.ACTIVE
    assert (after.round_number, after.turn_index) == (3, 1)
    assert after.tracker_message_id == before.tracker_message_id
    assert [p.id for p in after.participants] == [p.id for p in before.participants]
    renamed = after.participants[1]
    assert (renamed.name, renamed.initiative, renamed.note, renamed.user_id) == (
        "Ethan",
        20,
        "ok",
        10,
    )
    assert renamed.awaiting_roll_from == 10
    assert renamed.character_id == 5
    assert [(p.name, p.initiative, p.note) for p in (after.participants[0], after.participants[2])] == [
        ("Aria", 17, "ferida"),
        ("Goblin", 3, ""),
    ]


@pytest.mark.parametrize("phase", list(ScenePhase))
async def test_works_in_any_phase(
    service: SceneService, sessions: SqliteSessionRepository, phase: ScenePhase
) -> None:
    await save_scene(sessions, 100, [row("ethan", 5)], phase=phase)
    assert await service.rename_character(1, 5, "Ethan") == 1
    scene = await sessions.get_by_channel(100)
    assert scene is not None
    assert scene.phase == phase
    assert scene.participants[0].name == "Ethan"


async def test_the_panel_is_edited_in_place_for_each_changed_order(
    service: SceneService, sessions: SqliteSessionRepository, client: FakeClient
) -> None:
    await save_scene(sessions, 100, [row("ethan", 5)], message_id=1001)
    await save_scene(sessions, 200, [row("ethan", 5)], message_id=2002)
    await save_scene(sessions, 300, [row("Dora", 9, 13)], message_id=3003)
    assert await service.rename_character(1, 5, "Ethan") == 2
    first = client.edit_mock(100, 1001)
    second = client.edit_mock(200, 2002)
    assert first.await_count == 1
    assert second.await_count == 1
    assert client.edit_mock(300, 3003).await_count == 0
    # O painel novo traz o nome novo e ninguém é notificado.
    assert "Ethan" in first.await_args.kwargs["content"]
    assert "ethan" not in first.await_args.kwargs["content"]
    mentions = first.await_args.kwargs["allowed_mentions"]
    assert mentions.users is False and mentions.everyone is False and mentions.roles is False


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("falhou"),
        discord.HTTPException(MagicMock(status=500, reason="erro"), "erro"),
        discord.Forbidden(MagicMock(status=403, reason="proibido"), "sem permissão"),
    ],
)
async def test_failure_editing_a_panel_does_not_propagate_nor_stop_the_others(
    service: SceneService,
    sessions: SqliteSessionRepository,
    client: FakeClient,
    error: Exception,
) -> None:
    await save_scene(sessions, 100, [row("ethan", 5)], message_id=1001)
    await save_scene(sessions, 200, [row("ethan", 5)], message_id=2002)
    await save_scene(sessions, 300, [row("ethan", 5)], message_id=3003)
    client.edit_mock(100, 1001).side_effect = error
    result = await service.rename_character(1, 5, "Ethan")
    assert result == 3
    assert client.edit_mock(200, 2002).await_count == 1
    assert client.edit_mock(300, 3003).await_count == 1
    # O nome ficou gravado nas três, mesmo com o painel da primeira sem atualizar.
    for channel in (100, 200, 300):
        assert await names(sessions, channel) == ["Ethan"]


async def test_failure_in_the_last_panel_does_not_propagate(
    service: SceneService, sessions: SqliteSessionRepository, client: FakeClient
) -> None:
    await save_scene(sessions, 100, [row("ethan", 5)], message_id=1001)
    await save_scene(sessions, 200, [row("ethan", 5)], message_id=2002)
    client.edit_mock(200, 2002).side_effect = RuntimeError("falhou")
    assert await service.rename_character(1, 5, "Ethan") == 2
    assert client.edit_mock(100, 1001).await_count == 1


async def test_a_second_call_with_the_same_name_still_counts_the_orders(
    service: SceneService, sessions: SqliteSessionRepository
) -> None:
    await save_scene(sessions, 100, [row("ethan", 5)])
    assert await service.rename_character(1, 5, "Ethan") == 1
    assert await names(sessions, 100) == ["Ethan"]
    assert await service.rename_character(1, 5, "Ethan Novo") == 1
    assert await names(sessions, 100) == ["Ethan Novo"]
