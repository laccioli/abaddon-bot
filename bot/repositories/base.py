"""Interfaces de persistência. O resto do bot depende só destes Protocols.

A implementação atual é SQLite (`sqlite.py`); no futuro pode virar um cliente `httpx`
da API FastAPI do projeto `odr-forge` sem tocar em cogs, views ou domínio.
"""

from typing import Protocol

from bot.domain.models import Character, GameTable, Scene


class CharacterRepository(Protocol):
    async def list_by_owner(
        self, guild_id: int, user_id: int, *, channel_id: int | None = None
    ) -> list[Character]:
        """Personagens daquele dono naquele servidor, em ordem crescente de id.

        `is_default`: com `channel_id`, `True` só no principal do dono naquele canal;
        sem `channel_id`, sempre `False` (v4.2).
        """
        ...

    async def link(self, character: Character) -> Character:
        """Acrescenta um personagem ao dono e devolve com id.

        Se o dono já tem, no servidor, um personagem com o mesmo nome (`strip` +
        `casefold`), não cria outro: devolve o existente. O limite de personagens por
        jogador é conferido por quem chama. Nunca define principal (`is_default = False`).
        """
        ...

    async def unlink(self, guild_id: int, user_id: int, character_id: int) -> bool:
        """Apaga só se o personagem é daquele dono naquele servidor; `True` se apagou.

        Os registros de principal que apontavam para ele (em todos os canais) somem junto.
        """
        ...

    async def rename(self, guild_id: int, user_id: int, character_id: int, name: str) -> bool:
        """Troca o nome do personagem (v4.3); `True` se trocou.

        Só troca se o personagem é daquele dono naquele servidor e nenhum OUTRO personagem
        do mesmo dono no servidor tem o mesmo nome (`strip` + `casefold`); o próprio pode
        receber o mesmo nome com outra caixa. Nos outros casos (inclusive id inexistente)
        devolve `False` sem alterar nada. Id, dono e principais (`channel_defaults`) não
        mudam. O nome é gravado exatamente como recebido (quem chama já normalizou).
        """
        ...

    async def set_default(
        self, guild_id: int, user_id: int, character_id: int | None, *, channel_id: int
    ) -> bool:
        """Grava o principal do dono NAQUELE canal (substitui o anterior) (v4.2).

        Id que não é daquele dono naquele servidor → não muda nada e devolve `False`.
        `character_id=None` apaga o principal dele naquele canal e devolve `True`.
        Outros canais e outros donos nunca são tocados.
        """
        ...


class SessionRepository(Protocol):
    async def get_by_channel(self, channel_id: int) -> Scene | None: ...

    async def save(self, scene: Scene) -> Scene:
        """Insere (id None) ou atualiza por completo, com fase, participantes (inclusive
        `initiative` e `awaiting_roll_from`) e pontos de interesse."""
        ...

    async def delete(self, scene_id: int) -> None: ...

    async def list_all(self) -> list[Scene]: ...


class TableRepository(Protocol):
    """Mesas (v4.2): no máximo uma por canal."""

    async def get(self, channel_id: int) -> GameTable | None: ...

    async def save(self, table: GameTable) -> GameTable:
        """Cria ou substitui a mesa daquele `channel_id` (mestre e nome) e a devolve."""
        ...
