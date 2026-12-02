"""Implementação dos repositórios com `aiosqlite`."""

import asyncio
from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Self

import aiosqlite

from bot.domain.models import (
    Character,
    GameTable,
    Participant,
    PointOfInterest,
    Scene,
    ScenePhase,
)

MEMORY_DATABASE = ":memory:"
# Valor gravado em `scenes.mode` (coluna legada `NOT NULL` sem padrão nos bancos v1/v2).
SCENE_MODE: str = "order"

# Vários personagens por dono: sem `UNIQUE (guild_id, owner_user_id)` desde a v4.
# `is_default` (v4.1): coluna legada; desde a v4.2 fica no banco e nunca é lida nem escrita
# (o principal passou a ser por canal, na tabela `channel_defaults`).
_SCHEMA = """
CREATE TABLE IF NOT EXISTS characters (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id        INTEGER NOT NULL,
    owner_user_id   INTEGER NOT NULL,
    name            TEXT    NOT NULL,
    is_default      INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS scenes (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id            INTEGER NOT NULL,
    channel_id          INTEGER NOT NULL UNIQUE,
    gm_user_id          INTEGER NOT NULL,
    mode                TEXT    NOT NULL DEFAULT 'order',
    phase               TEXT    NOT NULL DEFAULT 'active',
    round_number        INTEGER NOT NULL DEFAULT 1,
    turn_index          INTEGER NOT NULL DEFAULT 0,
    tracker_message_id  INTEGER
);

CREATE TABLE IF NOT EXISTS participants (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    scene_id            INTEGER NOT NULL REFERENCES scenes (id) ON DELETE CASCADE,
    position            INTEGER NOT NULL,
    name                TEXT    NOT NULL,
    user_id             INTEGER,
    character_id        INTEGER,
    note                TEXT    NOT NULL DEFAULT '',
    roll                INTEGER,
    previous_roll       INTEGER,
    awaiting_roll_from  INTEGER
);

CREATE TABLE IF NOT EXISTS points_of_interest (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    scene_id  INTEGER NOT NULL REFERENCES scenes (id) ON DELETE CASCADE,
    position  INTEGER NOT NULL,
    text      TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_participants_scene ON participants (scene_id, position);
CREATE INDEX IF NOT EXISTS idx_poi_scene ON points_of_interest (scene_id, position);
"""
# Tabela temporária da reconstrução de `characters` (bancos v1 a v3). Nasce sem
# `is_default`: a coluna entra logo depois, pelo mesmo `ALTER` que migra os bancos v4.
_CHARACTERS_REBUILD = """
CREATE TABLE characters_v4 (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id        INTEGER NOT NULL,
    owner_user_id   INTEGER NOT NULL,
    name            TEXT    NOT NULL
)
"""
# Índice comum (não único) para `list_by_owner`; criado depois da migração, porque a
# reconstrução de `characters` apaga os índices da tabela antiga.
_CHARACTERS_INDEX = (
    "CREATE INDEX IF NOT EXISTS idx_characters_owner ON characters (guild_id, owner_user_id)"
)
_LEGACY_OWNER_UNIQUE: frozenset[str] = frozenset({"guild_id", "owner_user_id"})
# Tabelas da v4.2. Criadas DEPOIS da migração: assim a reconstrução de `characters` dos
# bancos v1 a v3 acontece sem nenhuma tabela filha apontando para ela (a chave estrangeira
# de `channel_defaults` nasce já ligada à tabela nova).
_SCHEMA_V42 = """
CREATE TABLE IF NOT EXISTS channel_defaults (
    channel_id    INTEGER NOT NULL,
    user_id       INTEGER NOT NULL,
    character_id  INTEGER NOT NULL REFERENCES characters (id) ON DELETE CASCADE,
    PRIMARY KEY (channel_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_channel_defaults_character ON channel_defaults (character_id);

CREATE TABLE IF NOT EXISTS game_tables (
    channel_id  INTEGER PRIMARY KEY,
    guild_id    INTEGER NOT NULL,
    gm_user_id  INTEGER NOT NULL,
    name        TEXT    NOT NULL DEFAULT ''
);
"""


class SqliteDatabase:
    """Conexão única compartilhada pelos repositórios.

    A conexão fica em modo autocommit e cada operação roda sob um `asyncio.Lock`, para
    que transações de corrotinas diferentes nunca se misturem na mesma conexão.
    """

    def __init__(self, connection: aiosqlite.Connection) -> None:
        self._connection = connection
        self._lock = asyncio.Lock()

    @classmethod
    async def connect(cls, database_path: str) -> Self:
        if database_path != MEMORY_DATABASE:
            Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        connection = await aiosqlite.connect(database_path, isolation_level=None)
        connection.row_factory = aiosqlite.Row
        try:
            await connection.execute("PRAGMA foreign_keys = ON")
            if database_path != MEMORY_DATABASE:
                # WAL + NORMAL: cada gravação custa um fsync a menos (v4.1, tempo de resposta).
                await connection.execute("PRAGMA journal_mode = WAL")
                await connection.execute("PRAGMA synchronous = NORMAL")
            # `executescript` faz COMMIT antes; a conexão está em autocommit, então tudo bem.
            await connection.executescript(_SCHEMA)
            await _migrate(connection)
            await connection.executescript(_SCHEMA_V42)
        except BaseException:
            await connection.close()
            raise
        return cls(connection)

    async def close(self) -> None:
        await self._connection.close()

    @asynccontextmanager
    async def read(self) -> AsyncIterator[aiosqlite.Connection]:
        async with self._lock:
            yield self._connection

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[aiosqlite.Connection]:
        async with self._lock:
            await self._connection.execute("BEGIN")
            try:
                yield self._connection
            except BaseException:
                await self._connection.execute("ROLLBACK")
                raise
            await self._connection.execute("COMMIT")


async def _column_names(connection: aiosqlite.Connection, table: str) -> set[str]:
    async with connection.execute(f"PRAGMA table_info({table})") as cursor:
        return {str(row["name"]) for row in await cursor.fetchall()}


async def _has_legacy_owner_unique(connection: aiosqlite.Connection) -> bool:
    """`characters` ainda tem um índice único exatamente sobre (guild_id, owner_user_id)?"""
    async with connection.execute("PRAGMA index_list(characters)") as cursor:
        indexes = list(await cursor.fetchall())
    for index in indexes:
        if not index["unique"]:
            continue
        name = str(index["name"]).replace('"', '""')
        async with connection.execute(f'PRAGMA index_info("{name}")') as cursor:
            columns = [str(row["name"]) for row in await cursor.fetchall()]
        if len(columns) == len(_LEGACY_OWNER_UNIQUE) and set(columns) == _LEGACY_OWNER_UNIQUE:
            return True
    return False


async def _rebuild_characters(connection: aiosqlite.Connection) -> None:
    """Recria `characters` sem a unicidade por dono, mantendo os ids (uma transação).

    As colunas legadas `color` e `avatar_url` (v1/v2) somem aqui. O contador do
    AUTOINCREMENT é preservado, para que ids de personagens apagados não sejam reusados.
    """
    await connection.execute("BEGIN")
    try:
        async with connection.execute(
            "SELECT seq FROM sqlite_sequence WHERE name = 'characters'"
        ) as cursor:
            row = await cursor.fetchone()
        sequence = 0 if row is None else int(row["seq"])
        await connection.execute("DROP TABLE IF EXISTS characters_v4")
        await connection.execute(_CHARACTERS_REBUILD)
        await connection.execute(
            "INSERT INTO characters_v4 (id, guild_id, owner_user_id, name) "
            "SELECT id, guild_id, owner_user_id, name FROM characters ORDER BY id"
        )
        await connection.execute("DROP TABLE characters")
        await connection.execute("ALTER TABLE characters_v4 RENAME TO characters")
        if sequence > 0:
            cursor = await connection.execute(
                "UPDATE sqlite_sequence SET seq = MAX(seq, ?) WHERE name = 'characters'",
                (sequence,),
            )
            updated = cursor.rowcount
            await cursor.close()
            if updated == 0:  # tabela vazia: a nova ainda não tem linha no contador
                await connection.execute(
                    "INSERT INTO sqlite_sequence (name, seq) VALUES ('characters', ?)",
                    (sequence,),
                )
    except BaseException:
        await connection.execute("ROLLBACK")
        raise
    await connection.execute("COMMIT")


async def _migrate(connection: aiosqlite.Connection) -> None:
    """Atualiza bancos criados pela v1, v2 e v3 (idempotente).

    - `participants` sem `roll`, `previous_roll` ou `awaiting_roll_from` → adiciona
      (anuláveis). `roll` guarda a iniciativa; `previous_roll` fica no banco, nunca é lida
      nem escrita.
    - `scenes` sem `phase` (v1 e v3) → adiciona com padrão `'active'`: ordens antigas viram
      `ACTIVE`, com os valores de `roll` como iniciativas.
    - `characters` com `UNIQUE (guild_id, owner_user_id)` → reconstruída sem a restrição.
    - `characters` sem `is_default` (todo banco anterior à v4.1, inclusive os da v4) →
      adiciona com padrão `0`, depois da reconstrução. Ninguém nasce com principal.
    - Colunas legadas ficam no lugar e são ignoradas: `participants.initiative`,
      `points_of_interest.resolved`, `characters.is_default` (desde a v4.2). `scenes.mode`
      não tem padrão nos bancos antigos: todo `INSERT` grava `'order'` explicitamente.
    - (v4.2) `channel_defaults` e `game_tables` são criadas por `connect` logo DEPOIS desta
      função. Principais marcados na v4.1 (`characters.is_default = 1`) não são migrados:
      eram do servidor inteiro e não há canal para associar.
    """
    columns = await _column_names(connection, "participants")
    for column in ("roll", "previous_roll", "awaiting_roll_from"):
        if column not in columns:
            await connection.execute(f"ALTER TABLE participants ADD COLUMN {column} INTEGER")
    if "phase" not in await _column_names(connection, "scenes"):
        await connection.execute(
            "ALTER TABLE scenes ADD COLUMN phase TEXT NOT NULL DEFAULT 'active'"
        )
    if await _has_legacy_owner_unique(connection):
        await _rebuild_characters(connection)
    if "is_default" not in await _column_names(connection, "characters"):
        await connection.execute(
            "ALTER TABLE characters ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0"
        )
    await connection.execute(_CHARACTERS_INDEX)


async def _fetch_id(connection: aiosqlite.Connection, sql: str, params: Iterable[object]) -> int:
    async with connection.execute(sql, tuple(params)) as cursor:
        row = await cursor.fetchone()
    if row is None:  # pragma: no cover - RETURNING sempre devolve a linha inserida
        raise RuntimeError("O banco não devolveu o id inserido.")
    return int(row[0])


def _character_from_row(row: aiosqlite.Row) -> Character:
    return Character(
        id=row["id"],
        guild_id=row["guild_id"],
        owner_user_id=row["owner_user_id"],
        name=row["name"],
        is_default=bool(row["is_default"]),
    )


class SqliteCharacterRepository:
    def __init__(self, database: SqliteDatabase) -> None:
        self._database = database

    async def list_by_owner(
        self, guild_id: int, user_id: int, *, channel_id: int | None = None
    ) -> list[Character]:
        """Personagens daquele dono naquele servidor, em ordem crescente de id.

        Com `channel_id`, `is_default` marca o principal do dono naquele canal; sem ele,
        `is_default` é sempre `False`.
        """
        async with self._database.read() as connection:
            return await _owner_characters(connection, guild_id, user_id, channel_id)

    async def link(self, character: Character) -> Character:
        """Acrescenta um personagem; nome repetido (mesmo dono, `casefold`) devolve o existente."""
        key = _name_key(character.name)
        async with self._database.transaction() as connection:
            existing = await _owner_characters(
                connection, character.guild_id, character.owner_user_id
            )
            for current in existing:
                if _name_key(current.name) == key:
                    return current
            # Nunca define principal (o valor recebido é ignorado). A coluna legada
            # `characters.is_default` não é escrita: fica com o padrão do banco.
            character_id = await _fetch_id(
                connection,
                "INSERT INTO characters (guild_id, owner_user_id, name) "
                "VALUES (?, ?, ?) RETURNING id",
                (character.guild_id, character.owner_user_id, character.name),
            )
        return character.model_copy(update={"id": character_id, "is_default": False})

    async def unlink(self, guild_id: int, user_id: int, character_id: int) -> bool:
        """Apaga só se o personagem é daquele dono naquele servidor; `True` se apagou.

        Os principais que apontavam para ele somem junto, em todos os canais: pelo
        `ON DELETE CASCADE` e, por garantia, por um `DELETE` explícito na mesma transação.
        """
        async with self._database.transaction() as connection:
            cursor = await connection.execute(
                "DELETE FROM characters WHERE id = ? AND guild_id = ? AND owner_user_id = ?",
                (character_id, guild_id, user_id),
            )
            removed = cursor.rowcount
            await cursor.close()
            if removed > 0:
                await connection.execute(
                    "DELETE FROM channel_defaults WHERE character_id = ?", (character_id,)
                )
        return removed > 0

    async def rename(self, guild_id: int, user_id: int, character_id: int, name: str) -> bool:
        """Troca o nome (v4.3) só se o personagem é daquele dono naquele servidor e nenhum
        OUTRO personagem dele no servidor tem o mesmo nome (`strip` + `casefold`).

        O próprio personagem pode receber o mesmo nome com outra caixa. Id, dono e principais
        (`channel_defaults`) não mudam. Grava `name` exatamente como recebido.
        """
        key = _name_key(name)
        async with self._database.transaction() as connection:
            owned = await _owner_characters(connection, guild_id, user_id)
            if not any(current.id == character_id for current in owned):
                return False
            if any(
                current.id != character_id and _name_key(current.name) == key
                for current in owned
            ):
                return False
            cursor = await connection.execute(
                "UPDATE characters SET name = ? "
                "WHERE id = ? AND guild_id = ? AND owner_user_id = ?",
                (name, character_id, guild_id, user_id),
            )
            updated = cursor.rowcount
            await cursor.close()
        return updated > 0

    async def set_default(
        self, guild_id: int, user_id: int, character_id: int | None, *, channel_id: int
    ) -> bool:
        """Grava o principal do dono naquele canal; `None` apaga o principal dele no canal."""
        async with self._database.transaction() as connection:
            if character_id is None:
                await connection.execute(
                    "DELETE FROM channel_defaults WHERE channel_id = ? AND user_id = ?",
                    (channel_id, user_id),
                )
                return True
            async with connection.execute(
                "SELECT 1 FROM characters WHERE id = ? AND guild_id = ? AND owner_user_id = ?",
                (character_id, guild_id, user_id),
            ) as cursor:
                if await cursor.fetchone() is None:
                    return False
            await connection.execute(
                "INSERT INTO channel_defaults (channel_id, user_id, character_id) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT (channel_id, user_id) DO UPDATE SET character_id = excluded.character_id",
                (channel_id, user_id, character_id),
            )
        return True


def _name_key(name: str) -> str:
    return name.strip().casefold()


async def _owner_characters(
    connection: aiosqlite.Connection,
    guild_id: int,
    user_id: int,
    channel_id: int | None = None,
) -> list[Character]:
    # Sem canal, `cd.channel_id = NULL` nunca casa: ninguém sai como principal.
    async with connection.execute(
        "SELECT c.id, c.guild_id, c.owner_user_id, c.name, "
        "(cd.character_id IS NOT NULL) AS is_default "
        "FROM characters AS c "
        "LEFT JOIN channel_defaults AS cd "
        "ON cd.channel_id = ? AND cd.user_id = c.owner_user_id AND cd.character_id = c.id "
        "WHERE c.guild_id = ? AND c.owner_user_id = ? ORDER BY c.id",
        (channel_id, guild_id, user_id),
    ) as cursor:
        rows = list(await cursor.fetchall())
    return [_character_from_row(row) for row in rows]


class SqliteSessionRepository:
    def __init__(self, database: SqliteDatabase) -> None:
        self._database = database

    async def get_by_channel(self, channel_id: int) -> Scene | None:
        async with self._database.read() as connection:
            async with connection.execute(
                "SELECT * FROM scenes WHERE channel_id = ?", (channel_id,)
            ) as cursor:
                row = await cursor.fetchone()
            if row is None:
                return None
            return await self._load_scene(connection, row)

    async def list_all(self) -> list[Scene]:
        async with self._database.read() as connection:
            async with connection.execute("SELECT * FROM scenes ORDER BY id") as cursor:
                rows = list(await cursor.fetchall())
            return [await self._load_scene(connection, row) for row in rows]

    async def delete(self, scene_id: int) -> None:
        async with self._database.transaction() as connection:
            await connection.execute("DELETE FROM scenes WHERE id = ?", (scene_id,))

    async def save(self, scene: Scene) -> Scene:
        saved = scene.model_copy(deep=True)
        async with self._database.transaction() as connection:
            values = (
                saved.guild_id,
                saved.channel_id,
                saved.gm_user_id,
                saved.phase.value,  # sempre explícito: 'collecting', 'active' ou 'reopened'
                saved.round_number,
                saved.turn_index,
                saved.tracker_message_id,
            )
            updated = 0
            if saved.id is not None:
                cursor = await connection.execute(
                    """
                    UPDATE scenes SET guild_id = ?, channel_id = ?, gm_user_id = ?,
                        phase = ?, round_number = ?, turn_index = ?, tracker_message_id = ?
                    WHERE id = ?
                    """,
                    (*values, saved.id),
                )
                updated = cursor.rowcount
                await cursor.close()
            if updated == 0:
                # `mode` sempre explícito: nos bancos v1/v2 a coluna é NOT NULL sem padrão.
                saved.id = await _fetch_id(
                    connection,
                    """
                    INSERT INTO scenes (id, guild_id, channel_id, gm_user_id, phase,
                        round_number, turn_index, tracker_message_id, mode)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    RETURNING id
                    """,
                    (saved.id, *values, SCENE_MODE),
                )

            # Regrava a lista inteira preservando os ids já existentes e a ordem (position).
            await connection.execute("DELETE FROM participants WHERE scene_id = ?", (saved.id,))
            for position, participant in enumerate(saved.participants):
                participant.id = await _fetch_id(
                    connection,
                    """
                    INSERT INTO participants (id, scene_id, position, name, user_id,
                        character_id, note, roll, awaiting_roll_from)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    RETURNING id
                    """,
                    (
                        participant.id,
                        saved.id,
                        position,
                        participant.name,
                        participant.user_id,
                        participant.character_id,
                        participant.note,
                        participant.initiative,  # a iniciativa mora na coluna `roll`
                        participant.awaiting_roll_from,
                    ),
                )

            await connection.execute(
                "DELETE FROM points_of_interest WHERE scene_id = ?", (saved.id,)
            )
            for position, point in enumerate(saved.points_of_interest):
                point.id = await _fetch_id(
                    connection,
                    """
                    INSERT INTO points_of_interest (id, scene_id, position, text)
                    VALUES (?, ?, ?, ?)
                    RETURNING id
                    """,
                    (point.id, saved.id, position, point.text),
                )
        return saved

    @staticmethod
    async def _load_scene(connection: aiosqlite.Connection, row: aiosqlite.Row) -> Scene:
        scene_id = int(row["id"])
        async with connection.execute(
            "SELECT * FROM participants WHERE scene_id = ? ORDER BY position", (scene_id,)
        ) as cursor:
            participants = [
                Participant(
                    id=p["id"],
                    name=p["name"],
                    user_id=p["user_id"],
                    character_id=p["character_id"],
                    note=p["note"],
                    initiative=p["roll"],
                    awaiting_roll_from=p["awaiting_roll_from"],
                )
                for p in await cursor.fetchall()
            ]
        async with connection.execute(
            "SELECT * FROM points_of_interest WHERE scene_id = ? ORDER BY position", (scene_id,)
        ) as cursor:
            points = [
                PointOfInterest(id=p["id"], text=p["text"]) for p in await cursor.fetchall()
            ]
        return Scene(
            id=scene_id,
            guild_id=row["guild_id"],
            channel_id=row["channel_id"],
            gm_user_id=row["gm_user_id"],
            phase=_phase_from_column(row["phase"]),
            round_number=row["round_number"],
            turn_index=row["turn_index"],
            tracker_message_id=row["tracker_message_id"],
            participants=participants,
            points_of_interest=points,
        )


def _phase_from_column(value: object) -> ScenePhase:
    """'collecting' → COLLECTING; 'reopened' → REOPENED; qualquer outro valor (inclusive o
    'initiative' da v2) → ACTIVE."""
    if value == ScenePhase.COLLECTING.value:
        return ScenePhase.COLLECTING
    if value == ScenePhase.REOPENED.value:
        return ScenePhase.REOPENED
    return ScenePhase.ACTIVE


class SqliteTableRepository:
    """Mesas por canal (v4.2), na tabela `game_tables`."""

    def __init__(self, database: SqliteDatabase) -> None:
        self._database = database

    async def get(self, channel_id: int) -> GameTable | None:
        async with self._database.read() as connection:
            async with connection.execute(
                "SELECT channel_id, guild_id, gm_user_id, name FROM game_tables "
                "WHERE channel_id = ?",
                (channel_id,),
            ) as cursor:
                row = await cursor.fetchone()
        if row is None:
            return None
        return GameTable(
            channel_id=row["channel_id"],
            guild_id=row["guild_id"],
            gm_user_id=row["gm_user_id"],
            name=row["name"],
        )

    async def save(self, table: GameTable) -> GameTable:
        """Cria ou substitui a mesa daquele `channel_id` (mestre e nome)."""
        async with self._database.transaction() as connection:
            await connection.execute(
                "INSERT INTO game_tables (channel_id, guild_id, gm_user_id, name) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT (channel_id) DO UPDATE SET guild_id = excluded.guild_id, "
                "gm_user_id = excluded.gm_user_id, name = excluded.name",
                (table.channel_id, table.guild_id, table.gm_user_id, table.name),
            )
        return table.model_copy()
