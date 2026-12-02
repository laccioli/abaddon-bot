"""Testes do repositório SQLite (contrato v4.1, seção 4).

Cobre vários personagens por dono, o personagem principal (``is_default`` / ``set_default``),
``phase`` / ``initiative`` / ``awaiting_roll_from`` e a migração de bancos v1, v2, v3 e v4
(montados com ``sqlite3``).

Bancos só em ``":memory:"`` ou no ``tmp_path`` do pytest.
"""

from __future__ import annotations

import sqlite3
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio

from bot.domain.models import (
    Character,
    GameTable,
    Participant,
    PointOfInterest,
    Scene,
    ScenePhase,
)
from bot.repositories.sqlite import (
    SqliteCharacterRepository,
    SqliteDatabase,
    SqliteSessionRepository,
    SqliteTableRepository,
)

V1_SCHEMA = """
CREATE TABLE characters (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, owner_user_id INTEGER NOT NULL,
    name TEXT NOT NULL, color INTEGER, avatar_url TEXT, UNIQUE (guild_id, owner_user_id));
CREATE TABLE scenes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, channel_id INTEGER NOT NULL UNIQUE,
    gm_user_id INTEGER NOT NULL, mode TEXT NOT NULL, round_number INTEGER NOT NULL DEFAULT 1,
    turn_index INTEGER NOT NULL DEFAULT 0, tracker_message_id INTEGER);
CREATE TABLE participants (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scene_id INTEGER NOT NULL REFERENCES scenes (id) ON DELETE CASCADE,
    position INTEGER NOT NULL, name TEXT NOT NULL, initiative INTEGER NOT NULL DEFAULT 0,
    user_id INTEGER, character_id INTEGER, note TEXT NOT NULL DEFAULT '');
CREATE TABLE points_of_interest (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scene_id INTEGER NOT NULL REFERENCES scenes (id) ON DELETE CASCADE,
    position INTEGER NOT NULL, text TEXT NOT NULL, resolved INTEGER NOT NULL DEFAULT 0);
"""

# v2: scenes ganha `phase` ('initiative' | 'active'); characters nasce sem color/avatar_url.
V2_SCHEMA = """
CREATE TABLE characters (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, owner_user_id INTEGER NOT NULL,
    name TEXT NOT NULL, UNIQUE (guild_id, owner_user_id));
CREATE TABLE scenes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, channel_id INTEGER NOT NULL UNIQUE,
    gm_user_id INTEGER NOT NULL, mode TEXT NOT NULL, phase TEXT NOT NULL DEFAULT 'active',
    round_number INTEGER NOT NULL DEFAULT 1,
    turn_index INTEGER NOT NULL DEFAULT 0, tracker_message_id INTEGER);
CREATE TABLE participants (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scene_id INTEGER NOT NULL REFERENCES scenes (id) ON DELETE CASCADE,
    position INTEGER NOT NULL, name TEXT NOT NULL, initiative INTEGER NOT NULL DEFAULT 0,
    user_id INTEGER, character_id INTEGER, note TEXT NOT NULL DEFAULT '');
CREATE TABLE points_of_interest (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scene_id INTEGER NOT NULL REFERENCES scenes (id) ON DELETE CASCADE,
    position INTEGER NOT NULL, text TEXT NOT NULL, resolved INTEGER NOT NULL DEFAULT 0);
"""

# v3: sem phase em scenes; participants com roll / previous_roll; characters com UNIQUE por dono.
V3_SCHEMA = """
CREATE TABLE characters (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, owner_user_id INTEGER NOT NULL,
    name TEXT NOT NULL, UNIQUE (guild_id, owner_user_id));
CREATE TABLE scenes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, channel_id INTEGER NOT NULL UNIQUE,
    gm_user_id INTEGER NOT NULL, mode TEXT NOT NULL DEFAULT 'order', round_number INTEGER NOT NULL DEFAULT 1,
    turn_index INTEGER NOT NULL DEFAULT 0, tracker_message_id INTEGER);
CREATE TABLE participants (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scene_id INTEGER NOT NULL REFERENCES scenes (id) ON DELETE CASCADE,
    position INTEGER NOT NULL, name TEXT NOT NULL, user_id INTEGER, character_id INTEGER,
    note TEXT NOT NULL DEFAULT '', roll INTEGER, previous_roll INTEGER);
CREATE TABLE points_of_interest (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scene_id INTEGER NOT NULL REFERENCES scenes (id) ON DELETE CASCADE,
    position INTEGER NOT NULL, text TEXT NOT NULL);
"""


# --------------------------------------------------------------------------- #
# Fixtures e auxiliares
# --------------------------------------------------------------------------- #


@pytest_asyncio.fixture
async def database() -> AsyncIterator[SqliteDatabase]:
    db = await SqliteDatabase.connect(":memory:")
    try:
        yield db
    finally:
        await db.close()


@pytest.fixture
def characters(database: SqliteDatabase) -> SqliteCharacterRepository:
    return SqliteCharacterRepository(database)


@pytest.fixture
def sessions(database: SqliteDatabase) -> SqliteSessionRepository:
    return SqliteSessionRepository(database)


def new_scene(channel_id: int = 100, **kwargs) -> Scene:  # type: ignore[no-untyped-def]
    data = {
        "guild_id": 1,
        "channel_id": channel_id,
        "gm_user_id": 7,
    }
    data.update(kwargs)
    return Scene(**data)


def hero(owner: int = 10, name: str = "Aria", guild: int = 1) -> Character:
    return Character(guild_id=guild, owner_user_id=owner, name=name)


def raw_columns(path: Path, table: str) -> list[str]:
    raw = sqlite3.connect(path)
    try:
        return [row[1] for row in raw.execute(f"PRAGMA table_info({table})")]
    finally:
        raw.close()


def raw_query(path: Path, sql: str) -> list[tuple]:  # type: ignore[type-arg]
    raw = sqlite3.connect(path)
    try:
        return raw.execute(sql).fetchall()
    finally:
        raw.close()


def owner_unique_indexes(path: Path) -> list[str]:
    """Índices únicos de ``characters`` exatamente sobre (guild_id, owner_user_id)."""
    raw = sqlite3.connect(path)
    try:
        found = []
        for row in raw.execute("PRAGMA index_list(characters)").fetchall():
            name, unique = row[1], row[2]
            if not unique:
                continue
            columns = [info[2] for info in raw.execute(f'PRAGMA index_info("{name}")')]
            if columns == ["guild_id", "owner_user_id"]:
                found.append(name)
        return found
    finally:
        raw.close()


# --------------------------------------------------------------------------- #
# Conexão
# --------------------------------------------------------------------------- #


async def test_connect_memory() -> None:
    db = await SqliteDatabase.connect(":memory:")
    await db.close()


async def test_connect_creates_parent_folder(tmp_path: Path) -> None:
    path = tmp_path / "nested" / "deeper" / "rpg.sqlite3"
    db = await SqliteDatabase.connect(str(path))
    await db.close()
    assert path.exists()


# --------------------------------------------------------------------------- #
# Personagens: vários por dono
# --------------------------------------------------------------------------- #


async def test_list_by_owner_without_link_is_empty(characters: SqliteCharacterRepository) -> None:
    assert await characters.list_by_owner(1, 10) == []


async def test_removed_methods_do_not_exist(characters: SqliteCharacterRepository) -> None:
    assert not hasattr(characters, "get_active")
    assert not hasattr(characters, "list_by_guild")


async def test_link_creates_with_id(characters: SqliteCharacterRepository) -> None:
    saved = await characters.link(hero())
    assert saved.id is not None
    assert saved.name == "Aria"
    assert saved.guild_id == 1
    assert saved.owner_user_id == 10


async def test_list_by_owner_returns_linked(characters: SqliteCharacterRepository) -> None:
    saved = await characters.link(hero())
    found = await characters.list_by_owner(1, 10)
    assert len(found) == 1
    assert found[0].id == saved.id
    assert (found[0].name, found[0].guild_id, found[0].owner_user_id) == ("Aria", 1, 10)


async def test_link_appends_instead_of_replacing(characters: SqliteCharacterRepository) -> None:
    first = await characters.link(hero(name="Aria"))
    second = await characters.link(hero(name="Bruna"))
    third = await characters.link(hero(name="Clara"))
    assert len({first.id, second.id, third.id}) == 3
    found = await characters.list_by_owner(1, 10)
    assert [c.name for c in found] == ["Aria", "Bruna", "Clara"]
    assert [c.id for c in found] == [first.id, second.id, third.id]


async def test_list_by_owner_is_ordered_by_ascending_id(
    characters: SqliteCharacterRepository,
) -> None:
    await characters.link(hero(name="Zed"))
    await characters.link(hero(name="Aria"))
    await characters.link(hero(name="Mid"))
    found = await characters.list_by_owner(1, 10)
    assert [c.name for c in found] == ["Zed", "Aria", "Mid"]
    ids = [c.id for c in found]
    assert ids == sorted(ids)  # type: ignore[type-var]


async def test_link_same_name_returns_existing(characters: SqliteCharacterRepository) -> None:
    first = await characters.link(hero(name="Aria"))
    again = await characters.link(hero(name="Aria"))
    assert again.id == first.id
    assert len(await characters.list_by_owner(1, 10)) == 1


@pytest.mark.parametrize("other", ["aria", "ARIA", "aRiA", "  Aria  ", " aria\t"])
async def test_link_same_name_with_other_case_or_spaces_returns_existing(
    characters: SqliteCharacterRepository, other: str
) -> None:
    first = await characters.link(hero(name="Aria"))
    again = await characters.link(hero(name=other))
    assert again.id == first.id
    assert again.name == "Aria"
    found = await characters.list_by_owner(1, 10)
    assert [(c.id, c.name) for c in found] == [(first.id, "Aria")]


async def test_link_name_comparison_uses_casefold(characters: SqliteCharacterRepository) -> None:
    first = await characters.link(hero(name="Straße"))
    again = await characters.link(hero(name="STRASSE"))
    assert again.id == first.id
    assert len(await characters.list_by_owner(1, 10)) == 1


async def test_link_similar_but_different_names_are_two_characters(
    characters: SqliteCharacterRepository,
) -> None:
    await characters.link(hero(name="Aria"))
    await characters.link(hero(name="Aria 2"))
    assert len(await characters.list_by_owner(1, 10)) == 2


async def test_same_name_is_allowed_for_other_owner_and_other_guild(
    characters: SqliteCharacterRepository,
) -> None:
    a = await characters.link(hero(owner=10, guild=1, name="Aria"))
    b = await characters.link(hero(owner=11, guild=1, name="Aria"))
    c = await characters.link(hero(owner=10, guild=2, name="Aria"))
    assert len({a.id, b.id, c.id}) == 3


async def test_list_by_owner_isolated_by_user(characters: SqliteCharacterRepository) -> None:
    await characters.link(hero(owner=10, name="Aria"))
    await characters.link(hero(owner=11, name="Bruna"))
    await characters.link(hero(owner=10, name="Clara"))
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["Aria", "Clara"]
    assert [c.name for c in await characters.list_by_owner(1, 11)] == ["Bruna"]
    assert await characters.list_by_owner(1, 12) == []


async def test_list_by_owner_isolated_by_guild(characters: SqliteCharacterRepository) -> None:
    await characters.link(hero(guild=1, name="Aria"))
    await characters.link(hero(guild=2, name="Bruna"))
    await characters.link(hero(guild=1, name="Clara"))
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["Aria", "Clara"]
    assert [c.name for c in await characters.list_by_owner(2, 10)] == ["Bruna"]
    assert await characters.list_by_owner(3, 10) == []


async def test_unlink_own_character_returns_true(characters: SqliteCharacterRepository) -> None:
    saved = await characters.link(hero())
    assert saved.id is not None
    assert await characters.unlink(1, 10, saved.id) is True
    assert await characters.list_by_owner(1, 10) == []


async def test_unlink_only_removes_the_chosen_one(characters: SqliteCharacterRepository) -> None:
    a = await characters.link(hero(name="Aria"))
    b = await characters.link(hero(name="Bruna"))
    c = await characters.link(hero(name="Clara"))
    assert b.id is not None
    assert await characters.unlink(1, 10, b.id) is True
    found = await characters.list_by_owner(1, 10)
    assert [(x.id, x.name) for x in found] == [(a.id, "Aria"), (c.id, "Clara")]


async def test_unlink_missing_id_returns_false(characters: SqliteCharacterRepository) -> None:
    await characters.link(hero())
    assert await characters.unlink(1, 10, 424242) is False
    assert len(await characters.list_by_owner(1, 10)) == 1


async def test_unlink_with_nothing_linked_returns_false(
    characters: SqliteCharacterRepository,
) -> None:
    assert await characters.unlink(1, 10, 1) is False


async def test_unlink_twice(characters: SqliteCharacterRepository) -> None:
    saved = await characters.link(hero())
    assert saved.id is not None
    assert await characters.unlink(1, 10, saved.id) is True
    assert await characters.unlink(1, 10, saved.id) is False


async def test_unlink_character_of_another_owner_returns_false(
    characters: SqliteCharacterRepository,
) -> None:
    theirs = await characters.link(hero(owner=11, name="Bruna"))
    assert theirs.id is not None
    assert await characters.unlink(1, 10, theirs.id) is False
    found = await characters.list_by_owner(1, 11)
    assert [c.id for c in found] == [theirs.id]


async def test_unlink_in_another_guild_returns_false(
    characters: SqliteCharacterRepository,
) -> None:
    saved = await characters.link(hero(guild=1))
    assert saved.id is not None
    assert await characters.unlink(2, 10, saved.id) is False
    assert len(await characters.list_by_owner(1, 10)) == 1


async def test_link_after_unlink_of_the_same_name(characters: SqliteCharacterRepository) -> None:
    first = await characters.link(hero(name="Aria"))
    assert first.id is not None
    await characters.unlink(1, 10, first.id)
    again = await characters.link(hero(name="Aria"))
    assert again.id is not None
    found = await characters.list_by_owner(1, 10)
    assert [c.name for c in found] == ["Aria"]
    assert found[0].id == again.id


async def test_can_link_many_characters_to_the_same_owner(
    characters: SqliteCharacterRepository,
) -> None:
    for i in range(12):
        await characters.link(hero(name=f"Personagem {i}"))
    found = await characters.list_by_owner(1, 10)
    assert [c.name for c in found] == [f"Personagem {i}" for i in range(12)]


# --------------------------------------------------------------------------- #
# Personagem principal POR CANAL (v4.2): set_default(..., channel_id=) e list_by_owner(channel_id=)
# --------------------------------------------------------------------------- #

CH = 500  # canal (mesa) usado na maioria dos testes
CH2 = 501


async def defaults_of(
    characters: SqliteCharacterRepository,
    guild: int = 1,
    owner: int = 10,
    channel: int | None = CH,
) -> list[tuple[str, bool]]:
    found = await characters.list_by_owner(guild, owner, channel_id=channel)
    return [(c.name, c.is_default) for c in found]


async def test_link_creates_without_default(characters: SqliteCharacterRepository) -> None:
    saved = await characters.link(hero(name="Aria"))
    assert saved.is_default is False
    assert await defaults_of(characters) == [("Aria", False)]


async def test_link_ignores_is_default_received(characters: SqliteCharacterRepository) -> None:
    wanted = Character(guild_id=1, owner_user_id=10, name="Aria", is_default=True)
    saved = await characters.link(wanted)
    assert saved.is_default is False
    assert await defaults_of(characters) == [("Aria", False)]


async def test_link_never_sets_a_default_in_any_channel(
    characters: SqliteCharacterRepository,
) -> None:
    await characters.link(Character(guild_id=1, owner_user_id=10, name="Aria", is_default=True))
    assert await defaults_of(characters, channel=CH) == [("Aria", False)]
    assert await defaults_of(characters, channel=CH2) == [("Aria", False)]
    assert await defaults_of(characters, channel=None) == [("Aria", False)]


async def test_link_ignoring_is_default_does_not_steal_the_default(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    assert first.id is not None
    assert await characters.set_default(1, 10, first.id, channel_id=CH) is True
    await characters.link(Character(guild_id=1, owner_user_id=10, name="Bruna", is_default=True))
    assert await defaults_of(characters) == [("Aria", True), ("Bruna", False)]


async def test_link_existing_name_keeps_its_default_flag(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    assert first.id is not None
    await characters.set_default(1, 10, first.id, channel_id=CH)
    again = await characters.link(hero(name="aria"))
    assert again.id == first.id
    assert await defaults_of(characters) == [("Aria", True)]


async def test_list_by_owner_without_channel_always_has_false(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    await characters.link(hero(name="Bruna"))
    assert first.id is not None
    await characters.set_default(1, 10, first.id, channel_id=CH)
    found = await characters.list_by_owner(1, 10)
    assert [(c.name, c.is_default) for c in found] == [("Aria", False), ("Bruna", False)]
    assert await defaults_of(characters, channel=None) == [("Aria", False), ("Bruna", False)]


async def test_list_by_owner_with_channel_marks_only_that_channel(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    second = await characters.link(hero(name="Bruna"))
    assert first.id is not None and second.id is not None
    await characters.set_default(1, 10, first.id, channel_id=CH)
    await characters.set_default(1, 10, second.id, channel_id=CH2)
    assert await defaults_of(characters, channel=CH) == [("Aria", True), ("Bruna", False)]
    assert await defaults_of(characters, channel=CH2) == [("Aria", False), ("Bruna", True)]
    assert await defaults_of(characters, channel=999) == [("Aria", False), ("Bruna", False)]


async def test_different_channels_keep_different_defaults_for_the_same_owner(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    second = await characters.link(hero(name="Bruna"))
    assert first.id is not None and second.id is not None
    assert await characters.set_default(1, 10, first.id, channel_id=CH) is True
    assert await characters.set_default(1, 10, second.id, channel_id=CH2) is True
    # trocar em um canal não toca no outro
    assert await characters.set_default(1, 10, second.id, channel_id=CH) is True
    assert await defaults_of(characters, channel=CH) == [("Aria", False), ("Bruna", True)]
    assert await defaults_of(characters, channel=CH2) == [("Aria", False), ("Bruna", True)]
    # limpar em um canal não toca no outro
    assert await characters.set_default(1, 10, None, channel_id=CH) is True
    assert await defaults_of(characters, channel=CH) == [("Aria", False), ("Bruna", False)]
    assert await defaults_of(characters, channel=CH2) == [("Aria", False), ("Bruna", True)]


async def test_set_default_marks_the_character(characters: SqliteCharacterRepository) -> None:
    await characters.link(hero(name="Aria"))
    second = await characters.link(hero(name="Bruna"))
    assert second.id is not None
    assert await characters.set_default(1, 10, second.id, channel_id=CH) is True
    assert await defaults_of(characters) == [("Aria", False), ("Bruna", True)]


async def test_set_default_swaps_leaving_only_one(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    second = await characters.link(hero(name="Bruna"))
    third = await characters.link(hero(name="Clara"))
    assert first.id is not None and second.id is not None and third.id is not None
    assert await characters.set_default(1, 10, first.id, channel_id=CH) is True
    assert await characters.set_default(1, 10, third.id, channel_id=CH) is True
    assert await defaults_of(characters) == [("Aria", False), ("Bruna", False), ("Clara", True)]
    assert await characters.set_default(1, 10, second.id, channel_id=CH) is True
    found = await characters.list_by_owner(1, 10, channel_id=CH)
    assert [c.is_default for c in found] == [False, True, False]
    assert sum(c.is_default for c in found) == 1


async def test_set_default_same_character_twice_is_ok(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    await characters.link(hero(name="Bruna"))
    assert first.id is not None
    assert await characters.set_default(1, 10, first.id, channel_id=CH) is True
    assert await characters.set_default(1, 10, first.id, channel_id=CH) is True
    assert await defaults_of(characters) == [("Aria", True), ("Bruna", False)]


async def test_set_default_none_clears_the_default_of_that_channel(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    await characters.link(hero(name="Bruna"))
    assert first.id is not None
    await characters.set_default(1, 10, first.id, channel_id=CH)
    assert await characters.set_default(1, 10, None, channel_id=CH) is True
    assert await defaults_of(characters) == [("Aria", False), ("Bruna", False)]


async def test_set_default_none_without_characters_returns_true(
    characters: SqliteCharacterRepository,
) -> None:
    assert await characters.set_default(1, 10, None, channel_id=CH) is True
    assert await characters.list_by_owner(1, 10, channel_id=CH) == []


async def test_set_default_with_id_of_another_owner_returns_false_and_changes_nothing(
    characters: SqliteCharacterRepository,
) -> None:
    mine = await characters.link(hero(owner=10, name="Aria"))
    await characters.link(hero(owner=10, name="Bruna"))
    theirs = await characters.link(hero(owner=11, name="Clara"))
    assert mine.id is not None and theirs.id is not None
    await characters.set_default(1, 10, mine.id, channel_id=CH)
    assert await characters.set_default(1, 10, theirs.id, channel_id=CH) is False
    assert await defaults_of(characters, owner=10) == [("Aria", True), ("Bruna", False)]
    assert await defaults_of(characters, owner=11) == [("Clara", False)]


async def test_set_default_with_missing_id_returns_false_and_changes_nothing(
    characters: SqliteCharacterRepository,
) -> None:
    mine = await characters.link(hero(name="Aria"))
    await characters.link(hero(name="Bruna"))
    assert mine.id is not None
    await characters.set_default(1, 10, mine.id, channel_id=CH)
    assert await characters.set_default(1, 10, 424242, channel_id=CH) is False
    assert await defaults_of(characters) == [("Aria", True), ("Bruna", False)]


async def test_set_default_with_id_of_another_guild_returns_false(
    characters: SqliteCharacterRepository,
) -> None:
    other_guild = await characters.link(hero(guild=2, name="Aria"))
    assert other_guild.id is not None
    assert await characters.set_default(1, 10, other_guild.id, channel_id=CH) is False
    assert await defaults_of(characters, guild=2) == [("Aria", False)]


async def test_set_default_is_isolated_by_owner(characters: SqliteCharacterRepository) -> None:
    mine = await characters.link(hero(owner=10, name="Aria"))
    theirs = await characters.link(hero(owner=11, name="Bruna"))
    assert mine.id is not None and theirs.id is not None
    await characters.set_default(1, 11, theirs.id, channel_id=CH)
    await characters.set_default(1, 10, mine.id, channel_id=CH)
    assert await defaults_of(characters, owner=10) == [("Aria", True)]
    assert await defaults_of(characters, owner=11) == [("Bruna", True)]
    await characters.set_default(1, 10, None, channel_id=CH)
    assert await defaults_of(characters, owner=10) == [("Aria", False)]
    assert await defaults_of(characters, owner=11) == [("Bruna", True)]


async def test_set_default_is_isolated_by_guild(characters: SqliteCharacterRepository) -> None:
    in_one = await characters.link(hero(guild=1, name="Aria"))
    in_two = await characters.link(hero(guild=2, name="Aria"))
    other_in_one = await characters.link(hero(guild=1, name="Bruna"))
    assert in_one.id is not None and in_two.id is not None and other_in_one.id is not None
    # canais do Discord são únicos no mundo: cada servidor usa o seu
    await characters.set_default(2, 10, in_two.id, channel_id=CH2)
    await characters.set_default(1, 10, other_in_one.id, channel_id=CH)
    assert await defaults_of(characters, guild=1) == [("Aria", False), ("Bruna", True)]
    assert await defaults_of(characters, guild=2, channel=CH2) == [("Aria", True)]
    await characters.set_default(1, 10, None, channel_id=CH)
    assert await defaults_of(characters, guild=1) == [("Aria", False), ("Bruna", False)]
    assert await defaults_of(characters, guild=2, channel=CH2) == [("Aria", True)]


async def test_unlink_default_leaves_owner_without_default(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    await characters.link(hero(name="Bruna"))
    assert first.id is not None
    await characters.set_default(1, 10, first.id, channel_id=CH)
    assert await characters.unlink(1, 10, first.id) is True
    assert await defaults_of(characters) == [("Bruna", False)]


async def test_unlink_default_clears_it_in_every_channel(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    second = await characters.link(hero(name="Bruna"))
    assert first.id is not None and second.id is not None
    await characters.set_default(1, 10, first.id, channel_id=CH)
    await characters.set_default(1, 10, first.id, channel_id=CH2)
    await characters.set_default(1, 10, second.id, channel_id=777)
    assert await characters.unlink(1, 10, first.id) is True
    assert await defaults_of(characters, channel=CH) == [("Bruna", False)]
    assert await defaults_of(characters, channel=CH2) == [("Bruna", False)]
    assert await defaults_of(characters, channel=777) == [("Bruna", True)]


async def test_unlink_not_default_keeps_the_default(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    second = await characters.link(hero(name="Bruna"))
    assert first.id is not None and second.id is not None
    await characters.set_default(1, 10, first.id, channel_id=CH)
    assert await characters.unlink(1, 10, second.id) is True
    assert await defaults_of(characters) == [("Aria", True)]


async def test_default_persists_after_reopen(tmp_path: Path) -> None:
    path = str(tmp_path / "default.sqlite3")
    db = await SqliteDatabase.connect(path)
    repo = SqliteCharacterRepository(db)
    await repo.link(hero(name="Aria"))
    second = await repo.link(hero(name="Bruna"))
    assert second.id is not None
    await repo.set_default(1, 10, second.id, channel_id=CH)
    await db.close()
    db = await SqliteDatabase.connect(path)
    try:
        repo = SqliteCharacterRepository(db)
        found = await repo.list_by_owner(1, 10, channel_id=CH)
        other_channel = await repo.list_by_owner(1, 10, channel_id=CH2)
    finally:
        await db.close()
    assert [(c.name, c.is_default) for c in found] == [("Aria", False), ("Bruna", True)]
    assert [c.is_default for c in other_channel] == [False, False]


# --------------------------------------------------------------------------- #
# Mesas (v4.2): SqliteTableRepository
# --------------------------------------------------------------------------- #


@pytest.fixture
def tables(database: SqliteDatabase) -> SqliteTableRepository:
    return SqliteTableRepository(database)


async def test_table_get_without_table_is_none(tables: SqliteTableRepository) -> None:
    assert await tables.get(100) is None


async def test_table_save_creates(tables: SqliteTableRepository) -> None:
    saved = await tables.save(GameTable(channel_id=100, guild_id=1, gm_user_id=7, name="RPG TAL"))
    assert saved == GameTable(channel_id=100, guild_id=1, gm_user_id=7, name="RPG TAL")
    assert await tables.get(100) == saved


async def test_table_save_without_name_stores_empty_name(tables: SqliteTableRepository) -> None:
    await tables.save(GameTable(channel_id=100, guild_id=1, gm_user_id=7))
    found = await tables.get(100)
    assert found is not None
    assert found.name == ""


async def test_table_save_again_replaces_gm_and_name(tables: SqliteTableRepository) -> None:
    await tables.save(GameTable(channel_id=100, guild_id=1, gm_user_id=7, name="Antiga"))
    replaced = await tables.save(
        GameTable(channel_id=100, guild_id=1, gm_user_id=8, name="Nova")
    )
    assert (replaced.gm_user_id, replaced.name) == (8, "Nova")
    found = await tables.get(100)
    assert found is not None
    assert (found.channel_id, found.guild_id, found.gm_user_id, found.name) == (100, 1, 8, "Nova")


async def test_table_save_again_can_clear_the_name(tables: SqliteTableRepository) -> None:
    await tables.save(GameTable(channel_id=100, guild_id=1, gm_user_id=7, name="Antiga"))
    await tables.save(GameTable(channel_id=100, guild_id=1, gm_user_id=7, name=""))
    found = await tables.get(100)
    assert found is not None and found.name == ""


async def test_tables_of_different_channels_are_independent(
    tables: SqliteTableRepository,
) -> None:
    await tables.save(GameTable(channel_id=100, guild_id=1, gm_user_id=7, name="A"))
    await tables.save(GameTable(channel_id=200, guild_id=1, gm_user_id=8, name="B"))
    await tables.save(GameTable(channel_id=300, guild_id=2, gm_user_id=9))
    first, second, third = await tables.get(100), await tables.get(200), await tables.get(300)
    assert first is not None and second is not None and third is not None
    assert (first.gm_user_id, first.name) == (7, "A")
    assert (second.gm_user_id, second.name) == (8, "B")
    assert (third.guild_id, third.gm_user_id, third.name) == (2, 9, "")
    await tables.save(GameTable(channel_id=100, guild_id=1, gm_user_id=70, name="A2"))
    again = await tables.get(200)
    assert again is not None and (again.gm_user_id, again.name) == (8, "B")
    assert await tables.get(400) is None


async def test_table_big_discord_ids(tables: SqliteTableRepository) -> None:
    big = 1_234_567_890_123_456_789
    await tables.save(GameTable(channel_id=big, guild_id=big - 1, gm_user_id=big - 2, name="X"))
    found = await tables.get(big)
    assert found is not None
    assert (found.guild_id, found.gm_user_id) == (big - 1, big - 2)


async def test_table_persists_after_reopen(tmp_path: Path) -> None:
    path = str(tmp_path / "tables.sqlite3")
    db = await SqliteDatabase.connect(path)
    await SqliteTableRepository(db).save(
        GameTable(channel_id=100, guild_id=1, gm_user_id=7, name="RPG TAL")
    )
    await db.close()
    db = await SqliteDatabase.connect(path)
    try:
        found = await SqliteTableRepository(db).get(100)
    finally:
        await db.close()
    assert found == GameTable(channel_id=100, guild_id=1, gm_user_id=7, name="RPG TAL")


# --------------------------------------------------------------------------- #
# Cenas
# --------------------------------------------------------------------------- #


async def test_get_by_channel_missing_is_none(sessions: SqliteSessionRepository) -> None:
    assert await sessions.get_by_channel(999) is None


async def test_list_all_empty(sessions: SqliteSessionRepository) -> None:
    assert await sessions.list_all() == []


async def test_save_inserts_and_assigns_ids(sessions: SqliteSessionRepository) -> None:
    scene = new_scene(
        participants=[Participant(name="Aria", initiative=15), Participant(name="Bob")],
        points_of_interest=[PointOfInterest(text="Porta")],
    )
    saved = await sessions.save(scene)
    assert saved.id is not None
    assert all(p.id is not None for p in saved.participants)
    assert all(p.id is not None for p in saved.points_of_interest)


async def test_save_roundtrip_all_fields(sessions: SqliteSessionRepository) -> None:
    scene = new_scene(
        phase=ScenePhase.ACTIVE,
        round_number=4,
        turn_index=1,
        tracker_message_id=123456789012345678,
        participants=[
            Participant(
                name="Aria", user_id=10, character_id=3, note="Sangrando", initiative=15,
                awaiting_roll_from=10,
            ),
            Participant(name="Goblin"),
        ],
        points_of_interest=[PointOfInterest(text="Porta"), PointOfInterest(text="Janela")],
    )
    await sessions.save(scene)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert loaded.guild_id == 1
    assert loaded.channel_id == 100
    assert loaded.gm_user_id == 7
    assert loaded.phase is ScenePhase.ACTIVE
    assert loaded.round_number == 4
    assert loaded.turn_index == 1
    assert loaded.tracker_message_id == 123456789012345678
    assert [p.name for p in loaded.participants] == ["Aria", "Goblin"]
    first = loaded.participants[0]
    assert (
        first.user_id, first.character_id, first.note, first.initiative, first.awaiting_roll_from
    ) == (10, 3, "Sangrando", 15, 10)
    second = loaded.participants[1]
    assert (second.user_id, second.character_id, second.note) == (None, None, "")
    assert (second.initiative, second.awaiting_roll_from) == (None, None)
    assert [p.text for p in loaded.points_of_interest] == ["Porta", "Janela"]


# --- phase ---


@pytest.mark.parametrize(
    "phase", [ScenePhase.COLLECTING, ScenePhase.ACTIVE, ScenePhase.REOPENED]
)
async def test_phase_persists(sessions: SqliteSessionRepository, phase: ScenePhase) -> None:
    saved = await sessions.save(new_scene(phase=phase))
    assert saved.phase is phase
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert loaded.phase is phase


async def test_new_scene_default_phase_is_collecting_in_storage(
    sessions: SqliteSessionRepository,
) -> None:
    await sessions.save(new_scene())
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert loaded.phase is ScenePhase.COLLECTING


async def test_phase_update_persists(sessions: SqliteSessionRepository) -> None:
    saved = await sessions.save(new_scene(phase=ScenePhase.COLLECTING))
    saved.phase = ScenePhase.ACTIVE
    await sessions.save(saved)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert loaded.phase is ScenePhase.ACTIVE
    saved.phase = ScenePhase.COLLECTING
    await sessions.save(saved)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert loaded.phase is ScenePhase.COLLECTING


async def test_phase_reopened_roundtrip_keeps_round_and_turn(
    sessions: SqliteSessionRepository,
) -> None:
    scene = new_scene(
        phase=ScenePhase.REOPENED,
        round_number=3,
        turn_index=1,
        participants=[
            Participant(name="A", user_id=1, initiative=20),
            Participant(name="B", user_id=2, initiative=10),
        ],
    )
    await sessions.save(scene)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert loaded.phase is ScenePhase.REOPENED
    assert (loaded.round_number, loaded.turn_index) == (3, 1)
    assert [(p.name, p.initiative) for p in loaded.participants] == [("A", 20), ("B", 10)]


async def test_phase_update_active_to_reopened_and_back(
    sessions: SqliteSessionRepository,
) -> None:
    saved = await sessions.save(new_scene(phase=ScenePhase.ACTIVE))
    saved.phase = ScenePhase.REOPENED
    await sessions.save(saved)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None and loaded.phase is ScenePhase.REOPENED
    saved.phase = ScenePhase.ACTIVE
    await sessions.save(saved)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None and loaded.phase is ScenePhase.ACTIVE


async def test_reopened_is_written_as_text_reopened(tmp_path: Path) -> None:
    path = tmp_path / "reopened.sqlite3"
    db = await SqliteDatabase.connect(str(path))
    await SqliteSessionRepository(db).save(new_scene(100, phase=ScenePhase.REOPENED))
    await db.close()
    assert dict(raw_query(path, "SELECT channel_id, phase FROM scenes")) == {100: "reopened"}


async def test_list_all_returns_phase(sessions: SqliteSessionRepository) -> None:
    await sessions.save(new_scene(100, phase=ScenePhase.COLLECTING))
    await sessions.save(new_scene(200, phase=ScenePhase.ACTIVE))
    await sessions.save(new_scene(300, phase=ScenePhase.REOPENED))
    by_channel = {s.channel_id: s.phase for s in await sessions.list_all()}
    assert by_channel == {
        100: ScenePhase.COLLECTING,
        200: ScenePhase.ACTIVE,
        300: ScenePhase.REOPENED,
    }


async def test_phase_is_written_explicitly_as_text(tmp_path: Path) -> None:
    path = tmp_path / "phase.sqlite3"
    db = await SqliteDatabase.connect(str(path))
    repo = SqliteSessionRepository(db)
    saved = await repo.save(new_scene(100, phase=ScenePhase.COLLECTING))
    await repo.save(new_scene(200, phase=ScenePhase.ACTIVE))
    assert saved.id is not None
    saved.phase = ScenePhase.ACTIVE
    await repo.save(saved)
    await db.close()
    rows = dict(raw_query(path, "SELECT channel_id, phase FROM scenes"))
    assert rows == {100: "active", 200: "active"}

    db = await SqliteDatabase.connect(str(path))
    repo = SqliteSessionRepository(db)
    again = await repo.get_by_channel(100)
    assert again is not None
    again.phase = ScenePhase.COLLECTING
    await repo.save(again)
    await db.close()
    assert dict(raw_query(path, "SELECT channel_id, phase FROM scenes"))[100] == "collecting"


@pytest.mark.parametrize(
    ("stored", "expected"),
    [
        ("collecting", ScenePhase.COLLECTING),
        ("active", ScenePhase.ACTIVE),
        ("reopened", ScenePhase.REOPENED),
        ("initiative", ScenePhase.ACTIVE),
        ("qualquer coisa", ScenePhase.ACTIVE),
        ("", ScenePhase.ACTIVE),
    ],
)
async def test_phase_read_mapping(tmp_path: Path, stored: str, expected: ScenePhase) -> None:
    path = tmp_path / "mapping.sqlite3"
    db = await SqliteDatabase.connect(str(path))
    await SqliteSessionRepository(db).save(new_scene())
    await db.close()
    raw = sqlite3.connect(path)
    try:
        raw.execute("UPDATE scenes SET phase = ?", (stored,))
        raw.commit()
    finally:
        raw.close()
    db = await SqliteDatabase.connect(str(path))
    try:
        loaded = await SqliteSessionRepository(db).get_by_channel(100)
    finally:
        await db.close()
    assert loaded is not None
    assert loaded.phase is expected


# --- initiative e awaiting_roll_from ---


async def test_initiative_and_awaiting_persist(sessions: SqliteSessionRepository) -> None:
    saved = await sessions.save(
        new_scene(
            participants=[
                Participant(name="A", initiative=12),
                Participant(name="B", awaiting_roll_from=7),
                Participant(name="C", initiative=3, awaiting_roll_from=20),
                Participant(name="D"),
            ]
        )
    )
    expected = [(12, None), (None, 7), (3, 20), (None, None)]
    assert [(p.initiative, p.awaiting_roll_from) for p in saved.participants] == expected
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert [(p.initiative, p.awaiting_roll_from) for p in loaded.participants] == expected


async def test_initiative_zero_and_negative_persist(sessions: SqliteSessionRepository) -> None:
    await sessions.save(
        new_scene(
            participants=[Participant(name="A", initiative=0), Participant(name="B", initiative=-3)]
        )
    )
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert [p.initiative for p in loaded.participants] == [0, -3]


async def test_initiative_and_awaiting_can_be_cleared_back_to_none(
    sessions: SqliteSessionRepository,
) -> None:
    saved = await sessions.save(
        new_scene(participants=[Participant(name="A", initiative=10, awaiting_roll_from=5)])
    )
    saved.participants[0].initiative = None
    saved.participants[0].awaiting_roll_from = None
    await sessions.save(saved)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert loaded.participants[0].initiative is None
    assert loaded.participants[0].awaiting_roll_from is None


async def test_awaiting_roll_from_big_discord_id(sessions: SqliteSessionRepository) -> None:
    big = 123456789012345678
    await sessions.save(new_scene(participants=[Participant(name="A", awaiting_roll_from=big)]))
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert loaded.participants[0].awaiting_roll_from == big


async def test_initiative_update_persists_keeping_participant_id(
    sessions: SqliteSessionRepository,
) -> None:
    saved = await sessions.save(new_scene(participants=[Participant(name="A")]))
    pid = saved.participants[0].id
    saved.participants[0].initiative = 18
    await sessions.save(saved)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert loaded.participants[0].id == pid
    assert loaded.participants[0].initiative == 18


async def test_initiative_is_stored_in_the_roll_column(tmp_path: Path) -> None:
    path = tmp_path / "column.sqlite3"
    db = await SqliteDatabase.connect(str(path))
    await SqliteSessionRepository(db).save(
        new_scene(
            participants=[
                Participant(name="A", initiative=14, awaiting_roll_from=3),
                Participant(name="B"),
            ]
        )
    )
    await db.close()
    rows = raw_query(path, "SELECT name, roll, awaiting_roll_from FROM participants ORDER BY position")
    assert rows == [("A", 14, 3), ("B", None, None)]


async def test_save_new_scene_with_reordered_participants_keeps_new_order(
    sessions: SqliteSessionRepository,
) -> None:
    saved = await sessions.save(
        new_scene(
            participants=[
                Participant(name="A", initiative=5),
                Participant(name="B", initiative=20),
                Participant(name="C", initiative=12),
            ]
        )
    )
    saved.participants.sort(key=lambda p: -(p.initiative or 0))
    await sessions.save(saved)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert [(p.name, p.initiative) for p in loaded.participants] == [
        ("B", 20), ("C", 12), ("A", 5),
    ]


# --- o resto do que já valia ---


async def test_save_updates_existing_scene(sessions: SqliteSessionRepository) -> None:
    saved = await sessions.save(new_scene())
    saved.round_number = 3
    saved.turn_index = 0
    saved.tracker_message_id = 555
    again = await sessions.save(saved)
    assert again.id == saved.id
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert loaded.id == saved.id
    assert loaded.round_number == 3
    assert loaded.tracker_message_id == 555
    assert len(await sessions.list_all()) == 1


async def test_participant_order_preserved(sessions: SqliteSessionRepository) -> None:
    names = ["Zed", "Aria", "Mid", "Bob", "Cora"]
    scene = new_scene(participants=[Participant(name=n) for n in names])
    await sessions.save(scene)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert [p.name for p in loaded.participants] == names


async def test_poi_order_preserved(sessions: SqliteSessionRepository) -> None:
    texts = ["c", "a", "b", "d"]
    await sessions.save(new_scene(points_of_interest=[PointOfInterest(text=t) for t in texts]))
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert [p.text for p in loaded.points_of_interest] == texts


async def test_ids_stable_between_saves(sessions: SqliteSessionRepository) -> None:
    saved = await sessions.save(
        new_scene(
            participants=[Participant(name="A"), Participant(name="B")],
            points_of_interest=[PointOfInterest(text="p1"), PointOfInterest(text="p2")],
        )
    )
    participant_ids = [p.id for p in saved.participants]
    poi_ids = [p.id for p in saved.points_of_interest]
    saved.participants[0].note = "Abalado"
    saved.points_of_interest[1].text = "p2 editado"
    again = await sessions.save(saved)
    assert [p.id for p in again.participants] == participant_ids
    assert [p.id for p in again.points_of_interest] == poi_ids
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert [p.id for p in loaded.participants] == participant_ids
    assert [p.id for p in loaded.points_of_interest] == poi_ids
    assert loaded.participants[0].note == "Abalado"
    assert loaded.points_of_interest[1].text == "p2 editado"


async def test_ids_stable_when_adding_and_removing(sessions: SqliteSessionRepository) -> None:
    saved = await sessions.save(new_scene(participants=[Participant(name=n) for n in "ABC"]))
    a, b, c = (p.id for p in saved.participants)
    saved.participants.pop(1)  # remove B
    saved.participants.insert(0, Participant(name="New"))
    again = await sessions.save(saved)
    assert [p.name for p in again.participants] == ["New", "A", "C"]
    assert again.participants[1].id == a
    assert again.participants[2].id == c
    assert again.participants[0].id is not None
    assert again.participants[0].id not in (a, b, c)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert [p.name for p in loaded.participants] == ["New", "A", "C"]
    assert [p.id for p in loaded.participants][1:] == [a, c]


async def test_removed_participant_is_gone(sessions: SqliteSessionRepository) -> None:
    saved = await sessions.save(
        new_scene(
            participants=[Participant(name="A"), Participant(name="B")],
            points_of_interest=[PointOfInterest(text="p1"), PointOfInterest(text="p2")],
        )
    )
    saved.participants.pop()
    saved.points_of_interest.pop(0)
    await sessions.save(saved)
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert [p.name for p in loaded.participants] == ["A"]
    assert [p.text for p in loaded.points_of_interest] == ["p2"]


async def test_get_by_channel_isolates_channels(sessions: SqliteSessionRepository) -> None:
    await sessions.save(new_scene(100, participants=[Participant(name="A")]))
    await sessions.save(new_scene(200, participants=[Participant(name="B")]))
    one = await sessions.get_by_channel(100)
    two = await sessions.get_by_channel(200)
    assert one is not None and two is not None
    assert [p.name for p in one.participants] == ["A"]
    assert [p.name for p in two.participants] == ["B"]
    assert one.id != two.id


async def test_list_all_returns_every_scene(sessions: SqliteSessionRepository) -> None:
    await sessions.save(new_scene(100, participants=[Participant(name="A", initiative=9)]))
    await sessions.save(new_scene(200))
    await sessions.save(new_scene(300))
    scenes = await sessions.list_all()
    assert sorted(s.channel_id for s in scenes) == [100, 200, 300]
    by_channel = {s.channel_id: s for s in scenes}
    assert [p.name for p in by_channel[100].participants] == ["A"]
    assert by_channel[100].participants[0].initiative == 9


async def test_delete_removes_scene(sessions: SqliteSessionRepository) -> None:
    saved = await sessions.save(new_scene(100))
    other = await sessions.save(new_scene(200))
    assert saved.id is not None
    await sessions.delete(saved.id)
    assert await sessions.get_by_channel(100) is None
    assert await sessions.get_by_channel(200) is not None
    assert [s.id for s in await sessions.list_all()] == [other.id]


async def test_delete_missing_scene_does_not_raise(sessions: SqliteSessionRepository) -> None:
    await sessions.delete(424242)


async def test_channel_can_be_reused_after_delete(sessions: SqliteSessionRepository) -> None:
    saved = await sessions.save(new_scene(100, participants=[Participant(name="A")]))
    assert saved.id is not None
    await sessions.delete(saved.id)
    again = await sessions.save(new_scene(100, participants=[Participant(name="B")]))
    loaded = await sessions.get_by_channel(100)
    assert loaded is not None
    assert loaded.id == again.id
    assert [p.name for p in loaded.participants] == ["B"]


async def test_one_scene_per_channel(sessions: SqliteSessionRepository) -> None:
    await sessions.save(new_scene(100, gm_user_id=1))
    try:
        await sessions.save(new_scene(100, gm_user_id=2))
    except Exception:  # noqa: BLE001 - o contrato não define a exceção; só a unicidade
        pass
    assert len([s for s in await sessions.list_all() if s.channel_id == 100]) == 1


async def test_delete_cascades_to_children(tmp_path: Path) -> None:
    path = tmp_path / "cascade.sqlite3"
    db = await SqliteDatabase.connect(str(path))
    repo = SqliteSessionRepository(db)
    saved = await repo.save(
        new_scene(
            participants=[Participant(name="A"), Participant(name="B")],
            points_of_interest=[PointOfInterest(text="p")],
        )
    )
    other = await repo.save(
        new_scene(200, participants=[Participant(name="C")], points_of_interest=[PointOfInterest(text="q")])
    )
    assert saved.id is not None
    await repo.delete(saved.id)
    await db.close()

    raw = sqlite3.connect(path)
    try:
        assert raw.execute("SELECT COUNT(*) FROM scenes").fetchone()[0] == 1
        assert raw.execute(
            "SELECT COUNT(*) FROM participants WHERE scene_id = ?", (saved.id,)
        ).fetchone()[0] == 0
        assert raw.execute(
            "SELECT COUNT(*) FROM points_of_interest WHERE scene_id = ?", (saved.id,)
        ).fetchone()[0] == 0
        assert raw.execute(
            "SELECT COUNT(*) FROM participants WHERE scene_id = ?", (other.id,)
        ).fetchone()[0] == 1
    finally:
        raw.close()


async def test_persistence_after_reopen(tmp_path: Path) -> None:
    path = str(tmp_path / "sub" / "persist.sqlite3")
    db = await SqliteDatabase.connect(path)
    chars = SqliteCharacterRepository(db)
    await chars.link(hero(name="Aria"))
    await chars.link(hero(name="Bruna"))
    await SqliteSessionRepository(db).save(
        new_scene(
            phase=ScenePhase.COLLECTING,
            round_number=2,
            participants=[
                Participant(name="Aria", note="Abalado", initiative=12, awaiting_roll_from=10)
            ],
            points_of_interest=[PointOfInterest(text="Porta")],
        )
    )
    await db.close()

    db2 = await SqliteDatabase.connect(path)
    try:
        listed = await SqliteCharacterRepository(db2).list_by_owner(1, 10)
        scene = await SqliteSessionRepository(db2).get_by_channel(100)
    finally:
        await db2.close()
    assert [c.name for c in listed] == ["Aria", "Bruna"]
    assert scene is not None
    assert scene.phase is ScenePhase.COLLECTING
    assert scene.round_number == 2
    assert [(p.name, p.note, p.initiative, p.awaiting_roll_from) for p in scene.participants] == [
        ("Aria", "Abalado", 12, 10)
    ]
    assert [p.text for p in scene.points_of_interest] == ["Porta"]


# --------------------------------------------------------------------------- #
# Schema de um banco novo
# --------------------------------------------------------------------------- #


async def test_new_database_schema(tmp_path: Path) -> None:
    path = tmp_path / "fresh.sqlite3"
    db = await SqliteDatabase.connect(str(path))
    await db.close()
    char_columns = set(raw_columns(path, "characters"))
    participant_columns = set(raw_columns(path, "participants"))
    scene_columns = set(raw_columns(path, "scenes"))
    assert "color" not in char_columns
    assert "avatar_url" not in char_columns
    assert {"roll", "awaiting_roll_from"} <= participant_columns
    assert "mode" in scene_columns
    assert "phase" in scene_columns


async def test_new_database_has_channel_defaults_and_game_tables(tmp_path: Path) -> None:
    path = tmp_path / "v42tables.sqlite3"
    db = await SqliteDatabase.connect(str(path))
    await db.close()
    assert {"channel_id", "user_id", "character_id"} <= set(raw_columns(path, "channel_defaults"))
    assert {"channel_id", "guild_id", "gm_user_id", "name"} <= set(
        raw_columns(path, "game_tables")
    )


async def test_new_database_has_no_unique_constraint_per_owner(tmp_path: Path) -> None:
    path = tmp_path / "nounique.sqlite3"
    db = await SqliteDatabase.connect(str(path))
    await db.close()
    assert owner_unique_indexes(path) == []


async def test_new_database_scene_mode_is_order(tmp_path: Path) -> None:
    path = tmp_path / "mode.sqlite3"
    db = await SqliteDatabase.connect(str(path))
    await SqliteSessionRepository(db).save(new_scene())
    await db.close()
    modes = [row[0] for row in raw_query(path, "SELECT mode FROM scenes")]
    assert modes == ["order"]


async def test_new_database_accepts_second_character_of_same_owner_after_reopen(
    tmp_path: Path,
) -> None:
    path = str(tmp_path / "second.sqlite3")
    db = await SqliteDatabase.connect(path)
    await SqliteCharacterRepository(db).link(hero(name="Aria"))
    await db.close()
    db = await SqliteDatabase.connect(path)
    try:
        await SqliteCharacterRepository(db).link(hero(name="Bruna"))
        found = await SqliteCharacterRepository(db).list_by_owner(1, 10)
    finally:
        await db.close()
    assert [c.name for c in found] == ["Aria", "Bruna"]


# --------------------------------------------------------------------------- #
# Migração v1, v2 e v3 -> v4
# --------------------------------------------------------------------------- #


def build_v1_database(path: Path) -> None:
    """Cria um banco no schema da v1 e popula, usando só a biblioteca padrão."""
    raw = sqlite3.connect(path)
    try:
        raw.executescript(V1_SCHEMA)
        raw.execute(
            "INSERT INTO characters (guild_id, owner_user_id, name, color, avatar_url) "
            "VALUES (1, 10, 'Velho Heroi', 16711680, 'https://exemplo.invalid/a.png')"
        )
        raw.execute(
            "INSERT INTO characters (guild_id, owner_user_id, name, color, avatar_url) "
            "VALUES (1, 11, 'Segunda', NULL, NULL)"
        )
        raw.execute(
            "INSERT INTO scenes (guild_id, channel_id, gm_user_id, mode, round_number, "
            "turn_index, tracker_message_id) VALUES (1, 500, 7, 'combat', 3, 1, 987654321)"
        )
        raw.execute(
            "INSERT INTO participants (scene_id, position, name, initiative, user_id, "
            "character_id, note) VALUES (1, 0, 'Velho Heroi', 18, 10, 1, 'Sangrando')"
        )
        raw.execute(
            "INSERT INTO participants (scene_id, position, name, initiative, user_id, "
            "character_id, note) VALUES (1, 1, 'Goblin', 9, NULL, NULL, '')"
        )
        raw.execute(
            "INSERT INTO points_of_interest (scene_id, position, text, resolved) "
            "VALUES (1, 0, 'Altar', 1)"
        )
        raw.commit()
    finally:
        raw.close()


def build_v2_database(path: Path) -> None:
    """Cria um banco no schema da v2 (com ``phase`` e sem color/avatar_url) e popula."""
    raw = sqlite3.connect(path)
    try:
        raw.executescript(V2_SCHEMA)
        raw.execute(
            "INSERT INTO characters (guild_id, owner_user_id, name) VALUES (1, 10, 'Velho Heroi')"
        )
        raw.execute(
            "INSERT INTO characters (guild_id, owner_user_id, name) VALUES (1, 11, 'Segunda')"
        )
        raw.execute(
            "INSERT INTO scenes (guild_id, channel_id, gm_user_id, mode, phase, round_number, "
            "turn_index, tracker_message_id) VALUES (1, 500, 7, 'investigation', 'initiative', 3, 1, 987654321)"
        )
        raw.execute(
            "INSERT INTO participants (scene_id, position, name, initiative, user_id, "
            "character_id, note) VALUES (1, 0, 'Velho Heroi', 18, 10, 1, 'Sangrando')"
        )
        raw.execute(
            "INSERT INTO participants (scene_id, position, name, initiative, user_id, "
            "character_id, note) VALUES (1, 1, 'Goblin', 9, NULL, NULL, '')"
        )
        raw.execute(
            "INSERT INTO points_of_interest (scene_id, position, text, resolved) "
            "VALUES (1, 0, 'Altar', 1)"
        )
        raw.commit()
    finally:
        raw.close()


def build_v3_database(path: Path) -> None:
    """Cria um banco no schema da v3 (roll / previous_roll, sem phase) e popula."""
    raw = sqlite3.connect(path)
    try:
        raw.executescript(V3_SCHEMA)
        raw.execute(
            "INSERT INTO characters (guild_id, owner_user_id, name) VALUES (1, 10, 'Velho Heroi')"
        )
        raw.execute(
            "INSERT INTO characters (guild_id, owner_user_id, name) VALUES (1, 11, 'Segunda')"
        )
        raw.execute(
            "INSERT INTO scenes (guild_id, channel_id, gm_user_id, mode, round_number, "
            "turn_index, tracker_message_id) VALUES (1, 500, 7, 'order', 3, 1, 987654321)"
        )
        raw.execute(
            "INSERT INTO participants (scene_id, position, name, user_id, character_id, note, "
            "roll, previous_roll) VALUES (1, 0, 'Velho Heroi', 10, 1, 'Sangrando', 18, 4)"
        )
        raw.execute(
            "INSERT INTO participants (scene_id, position, name, user_id, character_id, note, "
            "roll, previous_roll) VALUES (1, 1, 'Goblin', NULL, NULL, '', NULL, 9)"
        )
        raw.execute("INSERT INTO points_of_interest (scene_id, position, text) VALUES (1, 0, 'Altar')")
        raw.commit()
    finally:
        raw.close()


BUILDERS = {"v1": build_v1_database, "v2": build_v2_database, "v3": build_v3_database}

# Valor de `participants.roll` lido como `initiative`: só a v3 tinha a coluna `roll`.
# Na v1/v2 a coluna legada `initiative` é ignorada.
EXPECTED_INITIATIVES = {"v1": [None, None], "v2": [None, None], "v3": [18, None]}


@pytest.fixture
def v1_path(tmp_path: Path) -> Path:
    path = tmp_path / "v1.sqlite3"
    build_v1_database(path)
    return path


@pytest.fixture
def v3_path(tmp_path: Path) -> Path:
    path = tmp_path / "v3.sqlite3"
    build_v3_database(path)
    return path


@pytest.fixture(params=["v1", "v2", "v3"])
def old_path(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    path = tmp_path / f"{request.param}.sqlite3"
    BUILDERS[request.param](path)
    return path


async def test_migration_opens_old_database(old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    await db.close()


async def test_migration_adds_v4_columns(old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    await db.close()
    participant_columns = set(raw_columns(old_path, "participants"))
    scene_columns = set(raw_columns(old_path, "scenes"))
    assert {"roll", "previous_roll", "awaiting_roll_from"} <= participant_columns
    assert "phase" in scene_columns


async def test_migration_phase_column_defaults_to_active(old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    await db.close()
    raw = sqlite3.connect(old_path)
    try:
        info = {row[1]: row for row in raw.execute("PRAGMA table_info(scenes)")}
    finally:
        raw.close()
    assert info["phase"][2].upper() == "TEXT"
    assert info["phase"][3] == 1  # NOT NULL
    assert info["phase"][4] == "'active'"


async def test_migration_removes_owner_unique_constraint(old_path: Path) -> None:
    assert owner_unique_indexes(old_path) != []  # o banco antigo tem a restrição
    db = await SqliteDatabase.connect(str(old_path))
    await db.close()
    assert owner_unique_indexes(old_path) == []


async def test_migration_characters_table_loses_legacy_columns(old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    await db.close()
    columns = set(raw_columns(old_path, "characters"))
    assert {"id", "guild_id", "owner_user_id", "name"} <= columns
    assert "color" not in columns
    assert "avatar_url" not in columns


async def test_migration_keeps_characters_with_same_ids(old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    try:
        repo = SqliteCharacterRepository(db)
        mine = await repo.list_by_owner(1, 10)
        theirs = await repo.list_by_owner(1, 11)
    finally:
        await db.close()
    assert [(c.id, c.name, c.guild_id, c.owner_user_id) for c in mine] == [
        (1, "Velho Heroi", 1, 10)
    ]
    assert [(c.id, c.name, c.guild_id, c.owner_user_id) for c in theirs] == [(2, "Segunda", 1, 11)]


async def test_migration_keeps_scene_data_and_reads_old_order_as_active(old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    try:
        scenes = await SqliteSessionRepository(db).list_all()
    finally:
        await db.close()
    assert len(scenes) == 1
    scene = scenes[0]
    assert scene.id == 1
    assert scene.guild_id == 1
    assert scene.channel_id == 500
    assert scene.gm_user_id == 7
    assert scene.phase is ScenePhase.ACTIVE
    assert scene.round_number == 3
    assert scene.turn_index == 1
    assert scene.tracker_message_id == 987654321
    assert [(p.id, p.name, p.user_id, p.character_id, p.note) for p in scene.participants] == [
        (1, "Velho Heroi", 10, 1, "Sangrando"),
        (2, "Goblin", None, None, ""),
    ]
    assert [p.awaiting_roll_from for p in scene.participants] == [None, None]
    assert [p.text for p in scene.points_of_interest] == ["Altar"]


async def test_migration_reads_roll_as_initiative(old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    try:
        scene = await SqliteSessionRepository(db).get_by_channel(500)
    finally:
        await db.close()
    assert scene is not None
    assert [p.initiative for p in scene.participants] == EXPECTED_INITIATIVES[old_path.stem]


async def test_migration_v3_roll_values_become_initiatives(v3_path: Path) -> None:
    db = await SqliteDatabase.connect(str(v3_path))
    try:
        scene = await SqliteSessionRepository(db).get_by_channel(500)
    finally:
        await db.close()
    assert scene is not None
    assert [(p.name, p.initiative) for p in scene.participants] == [
        ("Velho Heroi", 18), ("Goblin", None),
    ]


async def test_migration_v2_initiative_phase_is_read_as_active(tmp_path: Path) -> None:
    path = tmp_path / "v2phases.sqlite3"
    build_v2_database(path)
    raw = sqlite3.connect(path)
    try:
        raw.execute(
            "INSERT INTO scenes (guild_id, channel_id, gm_user_id, mode, phase) "
            "VALUES (1, 501, 7, 'combat', 'active')"
        )
        raw.commit()
    finally:
        raw.close()
    db = await SqliteDatabase.connect(str(path))
    try:
        repo = SqliteSessionRepository(db)
        first = await repo.get_by_channel(500)
        second = await repo.get_by_channel(501)
    finally:
        await db.close()
    assert first is not None and second is not None
    assert first.phase is ScenePhase.ACTIVE
    assert second.phase is ScenePhase.ACTIVE


async def test_migration_second_character_of_the_same_owner_after_migration(
    old_path: Path,
) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    try:
        repo = SqliteCharacterRepository(db)
        second = await repo.link(hero(owner=10, name="Segundo Personagem"))
        assert second.id is not None
        assert second.id not in (1, 2)
        found = await repo.list_by_owner(1, 10)
        other = await repo.list_by_owner(1, 11)
    finally:
        await db.close()
    assert [(c.id, c.name) for c in found] == [(1, "Velho Heroi"), (second.id, "Segundo Personagem")]
    assert [c.id for c in other] == [2]

    db = await SqliteDatabase.connect(str(old_path))
    try:
        again = await SqliteCharacterRepository(db).list_by_owner(1, 10)
    finally:
        await db.close()
    assert [c.name for c in again] == ["Velho Heroi", "Segundo Personagem"]


async def test_migration_link_same_name_returns_existing_migrated_character(
    old_path: Path,
) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    try:
        repo = SqliteCharacterRepository(db)
        existing = await repo.link(hero(owner=10, name="velho heroi"))
        found = await repo.list_by_owner(1, 10)
    finally:
        await db.close()
    assert existing.id == 1
    assert len(found) == 1


async def test_migration_unlink_works(old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    try:
        repo = SqliteCharacterRepository(db)
        created = await repo.link(hero(owner=20, name="Nova"))
        assert created.id is not None
        assert await repo.unlink(1, 11, created.id) is False
        assert await repo.unlink(1, 20, created.id) is True
        assert await repo.unlink(1, 20, created.id) is False
        assert await repo.unlink(1, 10, 1) is True
        assert await repo.list_by_owner(1, 10) == []
        assert [c.id for c in await repo.list_by_owner(1, 11)] == [2]
    finally:
        await db.close()


async def test_migration_save_new_scene_works(old_path: Path) -> None:
    """`scenes.mode` é NOT NULL sem padrão nos bancos v1/v2: o INSERT precisa gravar `mode`."""
    db = await SqliteDatabase.connect(str(old_path))
    try:
        sessions = SqliteSessionRepository(db)
        fresh = await sessions.save(
            new_scene(
                600,
                phase=ScenePhase.COLLECTING,
                participants=[Participant(name="X", initiative=11, awaiting_roll_from=3)],
                points_of_interest=[PointOfInterest(text="Y")],
            )
        )
        assert fresh.id is not None and fresh.id != 1
        loaded = await sessions.get_by_channel(600)
    finally:
        await db.close()
    assert loaded is not None
    assert loaded.phase is ScenePhase.COLLECTING
    assert [(p.name, p.initiative, p.awaiting_roll_from) for p in loaded.participants] == [
        ("X", 11, 3)
    ]
    assert [p.text for p in loaded.points_of_interest] == ["Y"]

    db = await SqliteDatabase.connect(str(old_path))
    try:
        reopened = await SqliteSessionRepository(db).get_by_channel(600)
        old = await SqliteSessionRepository(db).get_by_channel(500)
    finally:
        await db.close()
    assert reopened is not None and reopened.phase is ScenePhase.COLLECTING
    assert old is not None and old.phase is ScenePhase.ACTIVE
    modes = {row[0] for row in raw_query(old_path, "SELECT mode FROM scenes WHERE channel_id = 600")}
    assert modes == {"order"}


async def test_migration_save_existing_scene_with_new_fields(old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    try:
        sessions = SqliteSessionRepository(db)
        scene = await sessions.get_by_channel(500)
        assert scene is not None
        scene.participants[0].initiative = 17
        scene.participants[1].awaiting_roll_from = 7
        scene.participants.append(Participant(name="Novato", initiative=1))
        await sessions.save(scene)
    finally:
        await db.close()

    db2 = await SqliteDatabase.connect(str(old_path))
    try:
        again = await SqliteSessionRepository(db2).get_by_channel(500)
    finally:
        await db2.close()
    assert again is not None
    assert again.phase is ScenePhase.ACTIVE
    assert [(p.name, p.initiative, p.awaiting_roll_from) for p in again.participants] == [
        ("Velho Heroi", 17, None),
        ("Goblin", None, 7),
        ("Novato", 1, None),
    ]


async def test_migration_legacy_columns_stay_in_place(old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    await db.close()
    participant_columns = raw_columns(old_path, "participants")
    poi_columns = raw_columns(old_path, "points_of_interest")
    if old_path.stem in ("v1", "v2"):
        assert "initiative" in participant_columns
        assert "resolved" in poi_columns


async def test_migration_is_idempotent(old_path: Path) -> None:
    for _ in range(3):
        db = await SqliteDatabase.connect(str(old_path))
        await db.close()
    db = await SqliteDatabase.connect(str(old_path))
    try:
        scene = await SqliteSessionRepository(db).get_by_channel(500)
        found = await SqliteCharacterRepository(db).list_by_owner(1, 10)
    finally:
        await db.close()
    assert scene is not None
    assert len(scene.participants) == 2
    assert scene.phase is ScenePhase.ACTIVE
    assert [(c.id, c.name) for c in found] == [(1, "Velho Heroi")]
    columns = raw_columns(old_path, "participants")
    for name in ("roll", "previous_roll", "awaiting_roll_from"):
        assert columns.count(name) == 1
    assert raw_columns(old_path, "scenes").count("phase") == 1
    assert owner_unique_indexes(old_path) == []


async def test_migration_does_not_overwrite_values_on_reopen(old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(old_path))
    try:
        repo = SqliteSessionRepository(db)
        scene = await repo.get_by_channel(500)
        assert scene is not None
        scene.phase = ScenePhase.COLLECTING
        scene.participants[0].initiative = 14
        scene.participants[1].awaiting_roll_from = 6
        await repo.save(scene)
        await SqliteCharacterRepository(db).link(hero(owner=10, name="Outro"))
    finally:
        await db.close()
    db = await SqliteDatabase.connect(str(old_path))
    try:
        again = await SqliteSessionRepository(db).get_by_channel(500)
        found = await SqliteCharacterRepository(db).list_by_owner(1, 10)
    finally:
        await db.close()
    assert again is not None
    assert again.phase is ScenePhase.COLLECTING
    assert (again.participants[0].initiative, again.participants[1].awaiting_roll_from) == (14, 6)
    assert [c.name for c in found] == ["Velho Heroi", "Outro"]


# --------------------------------------------------------------------------- #
# Migração de qualquer banco antigo (v1 a v4) -> v4.1: coluna is_default
# --------------------------------------------------------------------------- #

# v4: banco criado ou já migrado na v4 (o caso do banco real do dono): characters sem UNIQUE e
# sem is_default; scenes com phase; participants com roll / previous_roll / awaiting_roll_from.
V4_SCHEMA = """
CREATE TABLE characters (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, owner_user_id INTEGER NOT NULL,
    name TEXT NOT NULL);
CREATE TABLE scenes (
    id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, channel_id INTEGER NOT NULL UNIQUE,
    gm_user_id INTEGER NOT NULL, mode TEXT NOT NULL DEFAULT 'order', phase TEXT NOT NULL DEFAULT 'active',
    round_number INTEGER NOT NULL DEFAULT 1,
    turn_index INTEGER NOT NULL DEFAULT 0, tracker_message_id INTEGER);
CREATE TABLE participants (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scene_id INTEGER NOT NULL REFERENCES scenes (id) ON DELETE CASCADE,
    position INTEGER NOT NULL, name TEXT NOT NULL, user_id INTEGER, character_id INTEGER,
    note TEXT NOT NULL DEFAULT '', roll INTEGER, previous_roll INTEGER, awaiting_roll_from INTEGER);
CREATE TABLE points_of_interest (
    id INTEGER PRIMARY KEY AUTOINCREMENT, scene_id INTEGER NOT NULL REFERENCES scenes (id) ON DELETE CASCADE,
    position INTEGER NOT NULL, text TEXT NOT NULL);
"""


def build_v4_database(path: Path) -> None:
    """Banco no schema da v4 (sem is_default), com dois personagens do mesmo dono."""
    raw = sqlite3.connect(path)
    try:
        raw.executescript(V4_SCHEMA)
        raw.execute("INSERT INTO characters (guild_id, owner_user_id, name) VALUES (1, 10, 'Velho Heroi')")
        raw.execute("INSERT INTO characters (guild_id, owner_user_id, name) VALUES (1, 10, 'Segundo')")
        raw.execute("INSERT INTO characters (guild_id, owner_user_id, name) VALUES (1, 11, 'Outra Pessoa')")
        raw.execute(
            "INSERT INTO scenes (guild_id, channel_id, gm_user_id, mode, phase, round_number, "
            "turn_index, tracker_message_id) VALUES (1, 500, 7, 'order', 'collecting', 3, 1, 987654321)"
        )
        raw.execute(
            "INSERT INTO participants (scene_id, position, name, user_id, character_id, note, "
            "roll, previous_roll, awaiting_roll_from) "
            "VALUES (1, 0, 'Velho Heroi', 10, 1, 'Sangrando', 18, 4, NULL)"
        )
        raw.execute(
            "INSERT INTO participants (scene_id, position, name, user_id, character_id, note, "
            "roll, previous_roll, awaiting_roll_from) "
            "VALUES (1, 1, 'Goblin', NULL, NULL, '', NULL, 9, 7)"
        )
        raw.execute("INSERT INTO points_of_interest (scene_id, position, text) VALUES (1, 0, 'Altar')")
        raw.commit()
    finally:
        raw.close()


@pytest.fixture
def v4_path(tmp_path: Path) -> Path:
    path = tmp_path / "v4.sqlite3"
    build_v4_database(path)
    return path


@pytest.fixture(params=["v1", "v2", "v3", "v4"])
def any_old_path(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    path = tmp_path / f"{request.param}.sqlite3"
    {**BUILDERS, "v4": build_v4_database}[request.param](path)
    return path


async def test_v4_database_really_lacks_is_default(v4_path: Path) -> None:
    assert "is_default" not in raw_columns(v4_path, "characters")
    assert owner_unique_indexes(v4_path) == []
    assert [r[0] for r in raw_query(v4_path, "SELECT id FROM characters WHERE owner_user_id = 10")] == [1, 2]


async def test_migration_to_v41_creates_is_default_with_zero(any_old_path: Path) -> None:
    assert "is_default" not in raw_columns(any_old_path, "characters")
    db = await SqliteDatabase.connect(str(any_old_path))
    await db.close()
    assert "is_default" in raw_columns(any_old_path, "characters")
    assert raw_columns(any_old_path, "characters").count("is_default") == 1
    rows = raw_query(any_old_path, "SELECT is_default FROM characters")
    assert rows != []
    assert {row[0] for row in rows} == {0}


async def test_migration_to_v41_is_default_column_is_not_null_default_zero(
    any_old_path: Path,
) -> None:
    db = await SqliteDatabase.connect(str(any_old_path))
    await db.close()
    raw = sqlite3.connect(any_old_path)
    try:
        info = {row[1]: row for row in raw.execute("PRAGMA table_info(characters)")}
    finally:
        raw.close()
    assert info["is_default"][2].upper() == "INTEGER"
    assert info["is_default"][3] == 1
    assert str(info["is_default"][4]) == "0"


async def test_migration_to_v41_keeps_characters_ids_and_has_no_default(
    any_old_path: Path,
) -> None:
    db = await SqliteDatabase.connect(str(any_old_path))
    try:
        repo = SqliteCharacterRepository(db)
        mine = await repo.list_by_owner(1, 10)
        theirs = await repo.list_by_owner(1, 11)
    finally:
        await db.close()
    assert mine[0].id == 1
    assert mine[0].name == "Velho Heroi"
    assert all(c.is_default is False for c in mine)
    assert all(c.is_default is False for c in theirs)
    assert [c.owner_user_id for c in mine] == [10] * len(mine)


async def test_migration_to_v41_set_default_works_afterwards(any_old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(any_old_path))
    try:
        repo = SqliteCharacterRepository(db)
        extra = await repo.link(hero(owner=10, name="Terceiro"))
        assert extra.id is not None
        assert extra.is_default is False
        assert await repo.set_default(1, 10, extra.id, channel_id=CH) is True
        found = await repo.list_by_owner(1, 10, channel_id=CH)
        assert [c.is_default for c in found] == [False] * (len(found) - 1) + [True]
        assert await repo.set_default(1, 10, 1, channel_id=CH) is True
        found = await repo.list_by_owner(1, 10, channel_id=CH)
        assert [(c.id, c.is_default) for c in found if c.is_default] == [(1, True)]
        # Outro dono não é tocado.
        assert all(
            c.is_default is False for c in await repo.list_by_owner(1, 11, channel_id=CH)
        )
        assert await repo.set_default(1, 11, 1, channel_id=CH) is False
    finally:
        await db.close()


async def test_migration_to_v41_default_survives_reopen(any_old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(any_old_path))
    try:
        assert await SqliteCharacterRepository(db).set_default(1, 10, 1, channel_id=CH) is True
    finally:
        await db.close()
    for _ in range(2):
        db = await SqliteDatabase.connect(str(any_old_path))
        try:
            found = await SqliteCharacterRepository(db).list_by_owner(1, 10, channel_id=CH)
        finally:
            await db.close()
        assert found[0].id == 1
        assert found[0].is_default is True
        assert all(c.is_default is False for c in found[1:])
    assert raw_columns(any_old_path, "characters").count("is_default") == 1


async def test_migration_to_v41_keeps_scene_data(any_old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(any_old_path))
    try:
        scene = await SqliteSessionRepository(db).get_by_channel(500)
    finally:
        await db.close()
    assert scene is not None
    assert (scene.id, scene.guild_id, scene.gm_user_id) == (1, 1, 7)
    assert (scene.round_number, scene.turn_index, scene.tracker_message_id) == (3, 1, 987654321)
    assert [(p.id, p.name, p.user_id, p.character_id, p.note) for p in scene.participants] == [
        (1, "Velho Heroi", 10, 1, "Sangrando"),
        (2, "Goblin", None, None, ""),
    ]
    assert [p.text for p in scene.points_of_interest] == ["Altar"]


async def test_migration_v4_keeps_two_characters_of_the_same_owner(v4_path: Path) -> None:
    db = await SqliteDatabase.connect(str(v4_path))
    try:
        repo = SqliteCharacterRepository(db)
        mine = await repo.list_by_owner(1, 10)
        theirs = await repo.list_by_owner(1, 11)
    finally:
        await db.close()
    assert [(c.id, c.name, c.is_default) for c in mine] == [
        (1, "Velho Heroi", False),
        (2, "Segundo", False),
    ]
    assert [(c.id, c.name) for c in theirs] == [(3, "Outra Pessoa")]
    assert owner_unique_indexes(v4_path) == []


async def test_migration_v4_set_default_on_one_of_two_characters(v4_path: Path) -> None:
    db = await SqliteDatabase.connect(str(v4_path))
    try:
        repo = SqliteCharacterRepository(db)
        assert await repo.set_default(1, 10, 2, channel_id=CH) is True
        found = await repo.list_by_owner(1, 10, channel_id=CH)
        assert [(c.id, c.is_default) for c in found] == [(1, False), (2, True)]
        assert await repo.set_default(1, 10, 1, channel_id=CH) is True
        found = await repo.list_by_owner(1, 10, channel_id=CH)
        assert [(c.id, c.is_default) for c in found] == [(1, True), (2, False)]
        assert await repo.set_default(1, 10, None, channel_id=CH) is True
        found = await repo.list_by_owner(1, 10, channel_id=CH)
        assert [c.is_default for c in found] == [False, False]
    finally:
        await db.close()


async def test_migration_v4_keeps_phase_and_awaiting_roll_from(v4_path: Path) -> None:
    db = await SqliteDatabase.connect(str(v4_path))
    try:
        scene = await SqliteSessionRepository(db).get_by_channel(500)
    finally:
        await db.close()
    assert scene is not None
    assert scene.phase is ScenePhase.COLLECTING
    assert [(p.name, p.initiative, p.awaiting_roll_from) for p in scene.participants] == [
        ("Velho Heroi", 18, None),
        ("Goblin", None, 7),
    ]


async def test_migration_v4_is_idempotent(v4_path: Path) -> None:
    for _ in range(3):
        db = await SqliteDatabase.connect(str(v4_path))
        await db.close()
    assert raw_columns(v4_path, "characters").count("is_default") == 1
    assert raw_columns(v4_path, "participants").count("awaiting_roll_from") == 1
    assert raw_columns(v4_path, "scenes").count("phase") == 1
    db = await SqliteDatabase.connect(str(v4_path))
    try:
        found = await SqliteCharacterRepository(db).list_by_owner(1, 10)
    finally:
        await db.close()
    assert [c.id for c in found] == [1, 2]


# --------------------------------------------------------------------------- #
# Migração de qualquer banco antigo (v1 a v4.1) -> v4.2: channel_defaults e game_tables
# --------------------------------------------------------------------------- #

# v4.1: o schema da v4 mais `characters.is_default`, com um personagem marcado como principal.
V41_SCHEMA = V4_SCHEMA.replace(
    "name TEXT NOT NULL);\nCREATE TABLE scenes",
    "name TEXT NOT NULL, is_default INTEGER NOT NULL DEFAULT 0);\nCREATE TABLE scenes",
    1,
)


def build_v41_database(path: Path) -> None:
    """Banco no schema da v4.1: `is_default` presente, com 'Segundo' (id 2) como principal."""
    raw = sqlite3.connect(path)
    try:
        raw.executescript(V41_SCHEMA)
        raw.execute(
            "INSERT INTO characters (guild_id, owner_user_id, name, is_default) "
            "VALUES (1, 10, 'Velho Heroi', 0)"
        )
        raw.execute(
            "INSERT INTO characters (guild_id, owner_user_id, name, is_default) "
            "VALUES (1, 10, 'Segundo', 1)"
        )
        raw.execute(
            "INSERT INTO characters (guild_id, owner_user_id, name, is_default) "
            "VALUES (1, 11, 'Outra Pessoa', 0)"
        )
        raw.execute(
            "INSERT INTO scenes (guild_id, channel_id, gm_user_id, mode, phase, round_number, "
            "turn_index, tracker_message_id) VALUES (1, 500, 7, 'order', 'collecting', 3, 1, 987654321)"
        )
        raw.execute(
            "INSERT INTO participants (scene_id, position, name, user_id, character_id, note, "
            "roll, previous_roll, awaiting_roll_from) "
            "VALUES (1, 0, 'Velho Heroi', 10, 1, 'Sangrando', 18, 4, NULL)"
        )
        raw.execute(
            "INSERT INTO participants (scene_id, position, name, user_id, character_id, note, "
            "roll, previous_roll, awaiting_roll_from) "
            "VALUES (1, 1, 'Goblin', NULL, NULL, '', NULL, 9, 7)"
        )
        raw.execute("INSERT INTO points_of_interest (scene_id, position, text) VALUES (1, 0, 'Altar')")
        raw.commit()
    finally:
        raw.close()


@pytest.fixture
def v41_path(tmp_path: Path) -> Path:
    path = tmp_path / "v41.sqlite3"
    build_v41_database(path)
    return path


@pytest.fixture(params=["v1", "v2", "v3", "v4", "v41"])
def v42_old_path(request: pytest.FixtureRequest, tmp_path: Path) -> Path:
    path = tmp_path / f"{request.param}.sqlite3"
    {**BUILDERS, "v4": build_v4_database, "v41": build_v41_database}[request.param](path)
    return path


async def test_v41_database_really_has_a_marked_default(v41_path: Path) -> None:
    assert "is_default" in raw_columns(v41_path, "characters")
    assert raw_query(v41_path, "SELECT id FROM characters WHERE is_default = 1") == [(2,)]
    tables = {row[0] for row in raw_query(v41_path, "SELECT name FROM sqlite_master WHERE type='table'")}
    assert "channel_defaults" not in tables and "game_tables" not in tables


async def test_migration_to_v42_opens_twice_without_error(v42_old_path: Path) -> None:
    for _ in range(2):
        db = await SqliteDatabase.connect(str(v42_old_path))
        await db.close()


async def test_migration_to_v42_creates_channel_defaults_and_game_tables(
    v42_old_path: Path,
) -> None:
    db = await SqliteDatabase.connect(str(v42_old_path))
    await db.close()
    tables = {
        row[0] for row in raw_query(v42_old_path, "SELECT name FROM sqlite_master WHERE type='table'")
    }
    assert {"channel_defaults", "game_tables"} <= tables
    assert {"channel_id", "user_id", "character_id"} <= set(
        raw_columns(v42_old_path, "channel_defaults")
    )
    assert {"channel_id", "guild_id", "gm_user_id", "name"} <= set(
        raw_columns(v42_old_path, "game_tables")
    )
    assert raw_query(v42_old_path, "SELECT * FROM channel_defaults") == []
    assert raw_query(v42_old_path, "SELECT * FROM game_tables") == []


async def test_migration_to_v42_keeps_ids_and_data(v42_old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(v42_old_path))
    try:
        mine = await SqliteCharacterRepository(db).list_by_owner(1, 10)
        theirs = await SqliteCharacterRepository(db).list_by_owner(1, 11)
        scene = await SqliteSessionRepository(db).get_by_channel(500)
    finally:
        await db.close()
    assert mine[0].id == 1 and mine[0].name == "Velho Heroi"
    other_id = 2 if v42_old_path.stem in ("v1", "v2", "v3") else 3
    assert [c.id for c in theirs] == [other_id]
    assert scene is not None
    assert (scene.id, scene.guild_id, scene.gm_user_id) == (1, 1, 7)
    assert (scene.round_number, scene.turn_index, scene.tracker_message_id) == (3, 1, 987654321)
    assert [(p.id, p.name, p.user_id, p.character_id, p.note) for p in scene.participants] == [
        (1, "Velho Heroi", 10, 1, "Sangrando"),
        (2, "Goblin", None, None, ""),
    ]
    assert [p.text for p in scene.points_of_interest] == ["Altar"]


async def test_migration_to_v42_old_default_is_not_a_default_in_any_channel(
    v42_old_path: Path,
) -> None:
    db = await SqliteDatabase.connect(str(v42_old_path))
    try:
        repo = SqliteCharacterRepository(db)
        for channel in (None, CH, CH2, 500, 12345):
            for owner in (10, 11):
                found = await repo.list_by_owner(1, owner, channel_id=channel)
                assert all(c.is_default is False for c in found), (channel, owner)
    finally:
        await db.close()
    assert raw_query(v42_old_path, "SELECT * FROM channel_defaults") == []


async def test_migration_v41_marked_default_is_not_migrated(v41_path: Path) -> None:
    db = await SqliteDatabase.connect(str(v41_path))
    try:
        found = await SqliteCharacterRepository(db).list_by_owner(1, 10, channel_id=500)
    finally:
        await db.close()
    assert [(c.id, c.name, c.is_default) for c in found] == [
        (1, "Velho Heroi", False),
        (2, "Segundo", False),
    ]


async def test_migration_to_v42_set_default_per_channel_works_afterwards(
    v42_old_path: Path,
) -> None:
    db = await SqliteDatabase.connect(str(v42_old_path))
    try:
        repo = SqliteCharacterRepository(db)
        extra = await repo.link(hero(owner=10, name="Terceiro"))
        assert extra.id is not None
        assert await repo.set_default(1, 10, extra.id, channel_id=CH) is True
        assert await repo.set_default(1, 10, 1, channel_id=CH2) is True
        in_first = await repo.list_by_owner(1, 10, channel_id=CH)
        in_second = await repo.list_by_owner(1, 10, channel_id=CH2)
        assert [c.id for c in in_first if c.is_default] == [extra.id]
        assert [c.id for c in in_second if c.is_default] == [1]
        assert await repo.set_default(1, 11, 1, channel_id=CH) is False
    finally:
        await db.close()
    db = await SqliteDatabase.connect(str(v42_old_path))
    try:
        again = await SqliteCharacterRepository(db).list_by_owner(1, 10, channel_id=CH2)
    finally:
        await db.close()
    assert [c.id for c in again if c.is_default] == [1]


async def test_migration_to_v42_table_repository_works_afterwards(v42_old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(v42_old_path))
    try:
        tables = SqliteTableRepository(db)
        assert await tables.get(500) is None
        await tables.save(GameTable(channel_id=500, guild_id=1, gm_user_id=7, name="Mesa"))
    finally:
        await db.close()
    db = await SqliteDatabase.connect(str(v42_old_path))
    try:
        found = await SqliteTableRepository(db).get(500)
    finally:
        await db.close()
    assert found == GameTable(channel_id=500, guild_id=1, gm_user_id=7, name="Mesa")


async def test_migration_to_v42_unlink_clears_the_channel_default(v42_old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(v42_old_path))
    try:
        repo = SqliteCharacterRepository(db)
        assert await repo.set_default(1, 10, 1, channel_id=CH) is True
        assert await repo.unlink(1, 10, 1) is True
        remaining = await repo.list_by_owner(1, 10, channel_id=CH)
        assert 1 not in [c.id for c in remaining]
        assert all(c.is_default is False for c in remaining)
    finally:
        await db.close()
    assert raw_query(v42_old_path, "SELECT * FROM channel_defaults") == []


async def test_migration_to_v42_is_idempotent_and_keeps_new_data(v42_old_path: Path) -> None:
    db = await SqliteDatabase.connect(str(v42_old_path))
    try:
        assert await SqliteCharacterRepository(db).set_default(1, 10, 1, channel_id=CH) is True
        await SqliteTableRepository(db).save(
            GameTable(channel_id=CH, guild_id=1, gm_user_id=9, name="RPG TAL")
        )
    finally:
        await db.close()
    for _ in range(3):
        db = await SqliteDatabase.connect(str(v42_old_path))
        await db.close()
    db = await SqliteDatabase.connect(str(v42_old_path))
    try:
        found = await SqliteCharacterRepository(db).list_by_owner(1, 10, channel_id=CH)
        table = await SqliteTableRepository(db).get(CH)
    finally:
        await db.close()
    assert [c.id for c in found if c.is_default] == [1]
    assert table == GameTable(channel_id=CH, guild_id=1, gm_user_id=9, name="RPG TAL")
    assert raw_columns(v42_old_path, "characters").count("is_default") == 1
    assert owner_unique_indexes(v42_old_path) == []


# --------------------------------------------------------------------------- #
# v4.3: SqliteCharacterRepository.rename (contrato 0.3.4)
# --------------------------------------------------------------------------- #


async def test_rename_changes_the_name_and_keeps_the_id(
    characters: SqliteCharacterRepository,
) -> None:
    created = await characters.link(hero(name="Aria"))
    assert created.id is not None
    assert await characters.rename(1, 10, created.id, "Aria Nova") is True
    found = await characters.list_by_owner(1, 10)
    assert [(c.id, c.name) for c in found] == [(created.id, "Aria Nova")]


async def test_rename_only_touches_the_chosen_character(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    second = await characters.link(hero(name="Bruna"))
    assert second.id is not None
    assert await characters.rename(1, 10, second.id, "Carla") is True
    found = await characters.list_by_owner(1, 10)
    assert [(c.id, c.name) for c in found] == [(first.id, "Aria"), (second.id, "Carla")]


async def test_rename_only_the_case_of_the_own_name_is_allowed(
    characters: SqliteCharacterRepository,
) -> None:
    created = await characters.link(hero(name="ethan"))
    assert created.id is not None
    assert await characters.rename(1, 10, created.id, "Ethan") is True
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["Ethan"]


async def test_rename_to_the_exact_same_name_is_allowed(
    characters: SqliteCharacterRepository,
) -> None:
    created = await characters.link(hero(name="Aria"))
    assert created.id is not None
    assert await characters.rename(1, 10, created.id, "Aria") is True
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["Aria"]


async def test_rename_stores_exactly_the_received_name(
    characters: SqliteCharacterRepository,
) -> None:
    created = await characters.link(hero(name="Aria"))
    assert created.id is not None
    assert await characters.rename(1, 10, created.id, "ÉTHAN  da Silva_*") is True
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["ÉTHAN  da Silva_*"]


@pytest.mark.parametrize("duplicate", ["Bruna", "bruna", "BRUNA", "  bruna  ", "Bruna\t"])
async def test_rename_to_another_characters_name_returns_false_and_changes_nothing(
    characters: SqliteCharacterRepository, duplicate: str
) -> None:
    first = await characters.link(hero(name="Aria"))
    await characters.link(hero(name="Bruna"))
    assert first.id is not None
    assert await characters.rename(1, 10, first.id, duplicate) is False
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["Aria", "Bruna"]


async def test_rename_duplicate_check_uses_casefold(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    await characters.link(hero(name="Straße"))
    assert first.id is not None
    assert await characters.rename(1, 10, first.id, "STRASSE") is False
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["Aria", "Straße"]


async def test_rename_same_name_in_another_owner_does_not_block(
    characters: SqliteCharacterRepository,
) -> None:
    mine = await characters.link(hero(owner=10, name="Aria"))
    await characters.link(hero(owner=20, name="Bruna"))
    assert mine.id is not None
    assert await characters.rename(1, 10, mine.id, "bruna") is True
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["bruna"]
    assert [c.name for c in await characters.list_by_owner(1, 20)] == ["Bruna"]


async def test_rename_same_name_in_another_guild_does_not_block(
    characters: SqliteCharacterRepository,
) -> None:
    mine = await characters.link(hero(guild=1, name="Aria"))
    await characters.link(hero(guild=2, name="Bruna"))
    assert mine.id is not None
    assert await characters.rename(1, 10, mine.id, "Bruna") is True
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["Bruna"]
    assert [c.name for c in await characters.list_by_owner(2, 10)] == ["Bruna"]


async def test_rename_id_of_another_owner_returns_false_and_changes_nothing(
    characters: SqliteCharacterRepository,
) -> None:
    theirs = await characters.link(hero(owner=20, name="Bruna"))
    await characters.link(hero(owner=10, name="Aria"))
    assert theirs.id is not None
    assert await characters.rename(1, 10, theirs.id, "Invasor") is False
    assert [c.name for c in await characters.list_by_owner(1, 20)] == ["Bruna"]
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["Aria"]


async def test_rename_id_of_another_guild_returns_false_and_changes_nothing(
    characters: SqliteCharacterRepository,
) -> None:
    elsewhere = await characters.link(hero(guild=2, name="Bruna"))
    assert elsewhere.id is not None
    assert await characters.rename(1, 10, elsewhere.id, "Outra") is False
    assert [c.name for c in await characters.list_by_owner(2, 10)] == ["Bruna"]


async def test_rename_missing_id_returns_false(characters: SqliteCharacterRepository) -> None:
    await characters.link(hero(name="Aria"))
    assert await characters.rename(1, 10, 9999, "Outra") is False
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["Aria"]


async def test_rename_with_nothing_linked_returns_false(
    characters: SqliteCharacterRepository,
) -> None:
    assert await characters.rename(1, 10, 1, "Aria") is False
    assert await characters.list_by_owner(1, 10) == []


async def test_rename_after_unlink_returns_false(characters: SqliteCharacterRepository) -> None:
    created = await characters.link(hero(name="Aria"))
    assert created.id is not None
    assert await characters.unlink(1, 10, created.id) is True
    assert await characters.rename(1, 10, created.id, "Outra") is False
    assert await characters.list_by_owner(1, 10) == []


async def test_rename_keeps_the_channel_default(characters: SqliteCharacterRepository) -> None:
    first = await characters.link(hero(name="aria"))
    await characters.link(hero(name="Bruna"))
    assert first.id is not None
    assert await characters.set_default(1, 10, first.id, channel_id=CH) is True
    assert await characters.set_default(1, 10, first.id, channel_id=CH2) is True
    assert await characters.rename(1, 10, first.id, "Aria") is True
    assert await defaults_of(characters, channel=CH) == [("Aria", True), ("Bruna", False)]
    assert await defaults_of(characters, channel=CH2) == [("Aria", True), ("Bruna", False)]
    found = await characters.list_by_owner(1, 10, channel_id=CH)
    assert found[0].id == first.id


async def test_rename_keeps_the_owner_and_guild(characters: SqliteCharacterRepository) -> None:
    created = await characters.link(hero(owner=10, guild=1, name="Aria"))
    assert created.id is not None
    assert await characters.rename(1, 10, created.id, "Nova") is True
    found = (await characters.list_by_owner(1, 10))[0]
    assert (found.guild_id, found.owner_user_id, found.id) == (1, 10, created.id)


async def test_rename_failed_does_not_touch_the_default(
    characters: SqliteCharacterRepository,
) -> None:
    first = await characters.link(hero(name="Aria"))
    await characters.link(hero(name="Bruna"))
    assert first.id is not None
    await characters.set_default(1, 10, first.id, channel_id=CH)
    assert await characters.rename(1, 10, first.id, "bruna") is False
    assert await defaults_of(characters) == [("Aria", True), ("Bruna", False)]


async def test_rename_allows_linking_the_old_name_again(
    characters: SqliteCharacterRepository,
) -> None:
    created = await characters.link(hero(name="Aria"))
    assert created.id is not None
    assert await characters.rename(1, 10, created.id, "Nova") is True
    again = await characters.link(hero(name="Aria"))
    assert again.id != created.id
    assert [c.name for c in await characters.list_by_owner(1, 10)] == ["Nova", "Aria"]


async def test_rename_persists_after_reopen(tmp_path: Path) -> None:
    path = str(tmp_path / "rename.sqlite3")
    db = await SqliteDatabase.connect(path)
    try:
        repo = SqliteCharacterRepository(db)
        created = await repo.link(hero(name="ethan"))
        assert created.id is not None
        assert await repo.rename(1, 10, created.id, "Ethan") is True
    finally:
        await db.close()
    db = await SqliteDatabase.connect(path)
    try:
        found = await SqliteCharacterRepository(db).list_by_owner(1, 10)
    finally:
        await db.close()
    assert [c.name for c in found] == ["Ethan"]
