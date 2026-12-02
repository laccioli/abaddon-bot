"""Modelos de dados do domínio (Pydantic v2, mutáveis)."""

from enum import StrEnum
from typing import Final

from pydantic import BaseModel, Field

MAX_PARTICIPANTS: Final[int] = 25
MAX_POINTS_OF_INTEREST: Final[int] = 25
MAX_NAME_LENGTH: Final[int] = 80
MAX_NOTE_LENGTH: Final[int] = 100
MAX_POI_LENGTH: Final[int] = 100
MAX_CHARACTERS_PER_USER: Final[int] = 10  # personagens por jogador em cada servidor


class ScenePhase(StrEnum):
    COLLECTING = "collecting"  # coleta de iniciativas (antes do ▶️)
    ACTIVE = "active"  # rodadas em andamento, iniciativas travadas
    REOPENED = "reopened"  # rodada em andamento com a entrada reaberta (➕) (v4.2)


class Character(BaseModel):
    id: int | None = None
    guild_id: int
    owner_user_id: int
    name: str = Field(min_length=1, max_length=MAX_NAME_LENGTH)
    # Principal do dono NO CANAL consultado (v4.2); quem preenche é o repositório
    # (`list_by_owner` com `channel_id`).
    is_default: bool = False


class Participant(BaseModel):
    id: int | None = None
    name: str = Field(min_length=1, max_length=MAX_NAME_LENGTH)
    user_id: int | None = None  # None = NPC (iniciativa rolada em segredo pelo mestre)
    character_id: int | None = None
    note: str = Field(default="", max_length=MAX_NOTE_LENGTH)  # estado atual em texto livre
    initiative: int | None = None  # None = ainda sem iniciativa
    # Id do usuário cuja PRÓXIMA rolagem vira a iniciativa desta linha (pedido do /rerolar).
    awaiting_roll_from: int | None = None


class PointOfInterest(BaseModel):
    id: int | None = None
    text: str = Field(min_length=1, max_length=MAX_POI_LENGTH)


class Scene(BaseModel):
    """A "ordem de jogada" de um canal."""

    id: int | None = None
    guild_id: int
    channel_id: int
    gm_user_id: int
    phase: ScenePhase = ScenePhase.COLLECTING
    round_number: int = Field(default=1, ge=1)
    turn_index: int = Field(default=0, ge=0)  # índice em `participants`; ignorado na coleta
    tracker_message_id: int | None = None
    participants: list[Participant] = Field(default_factory=list, max_length=MAX_PARTICIPANTS)
    points_of_interest: list[PointOfInterest] = Field(
        default_factory=list, max_length=MAX_POINTS_OF_INTEREST
    )


class GameTable(BaseModel):
    """A "mesa" de um chat (v4.2): o mestre fixo do canal e, opcionalmente, um nome."""

    channel_id: int
    guild_id: int
    gm_user_id: int  # mestre fixo deste chat
    name: str = Field(default="", max_length=MAX_NAME_LENGTH)  # "" = sem nome
