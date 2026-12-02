"""Ordem de jogada: coleta de iniciativas, rodada travada, ponteiro do turno e rodadas.

Fluxo: `/ordem` abre a cena em `COLLECTING`; cada rolagem de quem tem personagem vinculado
entra (ou atualiza) com o valor como iniciativa. O `▶️` (`start_round`) ordena do maior para
o menor, trava as iniciativas e começa a rodada 1. Depois disso só mexe na iniciativa
quem tem `awaiting_roll_from` apontando para quem rolou (`/rerolar`). NPCs entram pelo
`add_npc` já com a iniciativa pronta (rolada em segredo no modal do `👤`). O `➕`
(`reopen_collection`) reabre a entrada com a rodada em andamento (`REOPENED`): quem ainda não
está na ordem entra ao rolar, quem já está não muda, e o `▶️` fecha a entrada sem mexer na vez.

Lógica pura: nada de `discord` aqui. As funções que recebem `scene` mutam a cena.
"""

from collections.abc import Sequence
from enum import StrEnum

from pydantic import BaseModel

from bot.domain.models import (
    MAX_NAME_LENGTH,
    MAX_PARTICIPANTS,
    Character,
    Participant,
    Scene,
    ScenePhase,
)


class TurnState(BaseModel, frozen=True):
    turn_index: int = 0
    round_number: int = 1


class RollEffect(StrEnum):
    NONE = "none"  # a rolagem não mexe no painel
    JOINED = "joined"  # entrou na ordem (fase de coleta)
    UPDATED = "updated"  # já estava na ordem: iniciativa atualizada (coleta)
    REROLLED = "rerolled"  # atendeu a um /rerolar
    CHOOSE_CHARACTER = "choose_character"  # tem 2+ personagens: precisa escolher qual entra
    FULL = "full"  # entraria, mas a ordem já tem 25 participantes
    NO_CHARACTER = "no_character"  # entrada aberta e quem rolou não tem personagem (v4.2)


# --------------------------------------------------------------------------- funções de lista


def advance_turn(state: TurnState, participant_count: int) -> TurnState:
    """Passa para o próximo participante; ao voltar para o primeiro, soma uma rodada."""
    if participant_count <= 0:
        raise ValueError("Não há participantes para avançar o turno.")
    if not 0 <= state.turn_index < participant_count:
        # Ponteiro fora da faixa: trata como fim de ciclo.
        return TurnState(turn_index=0, round_number=state.round_number + 1)
    next_index = (state.turn_index + 1) % participant_count
    next_round = state.round_number + 1 if next_index == 0 else state.round_number
    return TurnState(turn_index=next_index, round_number=next_round)


def rewind_turn(state: TurnState, participant_count: int) -> TurnState:
    """Volta para o participante anterior; do primeiro, volta para o último da rodada anterior."""
    if participant_count <= 0:
        raise ValueError("Não há participantes para voltar o turno.")
    last = participant_count - 1
    if state.turn_index >= participant_count:
        return TurnState(turn_index=last, round_number=state.round_number)
    if state.turn_index > 0:
        return TurnState(turn_index=state.turn_index - 1, round_number=state.round_number)
    if state.round_number > 1:
        return TurnState(turn_index=last, round_number=state.round_number - 1)
    return TurnState(turn_index=state.turn_index, round_number=state.round_number)


def remove_participant(
    participants: Sequence[Participant], turn_index: int, position: int
) -> tuple[list[Participant], int]:
    """Remove o participante em `position` e ajusta o ponteiro do turno."""
    if not 0 <= position < len(participants):
        raise IndexError(f"Posição {position} fora da lista de participantes.")
    remaining = [participant for index, participant in enumerate(participants) if index != position]
    if not remaining:
        return remaining, 0
    if position < turn_index:
        new_index = turn_index - 1
    else:
        # Removido depois do atual: inalterado. Removido o atual: passa a apontar para o seguinte.
        new_index = turn_index
    if not 0 <= new_index < len(remaining):
        new_index = 0
    return remaining, new_index


def move_participant(
    participants: Sequence[Participant], turn_index: int, source: int, target: int
) -> tuple[list[Participant], int]:
    """Move o participante de `source` para `target`; o da vez continua sendo o da vez."""
    size = len(participants)
    if not 0 <= source < size:
        raise IndexError(f"Posição {source} fora da lista de participantes.")
    target = max(0, min(target, size - 1))
    result = list(participants)
    moved = result.pop(source)
    result.insert(target, moved)
    if not 0 <= turn_index < size:
        return result, turn_index
    if turn_index == source:
        return result, target
    # Posição de quem estava na vez depois de tirar `source` e recolocar em `target`.
    index = turn_index - 1 if source < turn_index else turn_index
    if target <= index:
        index += 1
    return result, index


def format_round(round_number: int) -> str:
    """`1` → `"RODADA #01"`; `100` → `"RODADA #100"`."""
    return f"RODADA #{round_number:02d}"


# --------------------------------------------------------------------------- iniciativas


def sort_participants(participants: Sequence[Participant]) -> list[Participant]:
    """Lista nova em ordem decrescente de iniciativa; `None` no fim; ordenação estável."""
    with_value = [p for p in participants if p.initiative is not None]
    without = [p for p in participants if p.initiative is None]
    # `sorted` é estável: empates mantêm a ordem relativa.
    ordered = sorted(with_value, key=lambda p: -(p.initiative or 0))
    return [*ordered, *without]


def set_initiative(scene: Scene, index: int, value: int) -> int:
    """Grava a iniciativa de uma linha e a reposiciona sozinha; devolve o novo índice.

    Reinsere antes do primeiro dos demais com iniciativa `None` ou menor que `value` (empate
    fica depois de quem já tinha o valor). A ordem relativa dos outros não muda. Nas fases
    `ACTIVE` e `REOPENED` a vez continua com quem estava; na `COLLECTING`, `turn_index` fica `0`.
    """
    participants = scene.participants
    if not 0 <= index < len(participants):
        raise IndexError(f"Posição {index} fora da lista de participantes.")
    participant = participants[index]
    participant.initiative = value
    participant.awaiting_roll_from = None
    others = [p for position, p in enumerate(participants) if position != index]
    target = next(
        (
            position
            for position, other in enumerate(others)
            if other.initiative is None or other.initiative < value
        ),
        len(others),
    )
    # `move_participant` tira de `index` e reinsere em `target`: mesma lista que montar à mão.
    moved, turn_index = move_participant(participants, scene.turn_index, index, target)
    scene.participants = moved
    scene.turn_index = turn_index if scene.phase != ScenePhase.COLLECTING else 0
    return target


def _append_and_place(scene: Scene, participant: Participant, value: int) -> None:
    scene.participants = [*scene.participants, participant]
    set_initiative(scene, len(scene.participants) - 1, value)


def _character_participant(character: Character, user_id: int) -> Participant:
    return Participant(name=character.name, user_id=user_id, character_id=character.id)


def apply_roll(
    scene: Scene, user_id: int, value: int, characters: Sequence[Character]
) -> RollEffect:
    """O que uma rolagem de `user_id` (total `value`) faz no painel. Ver contrato 3.3."""
    # 1. Alguém aguarda a rolagem desta pessoa (/rerolar), em qualquer fase.
    for index, participant in enumerate(scene.participants):
        if participant.awaiting_roll_from == user_id:
            set_initiative(scene, index, value)
            return RollEffect.REROLLED
    # 2. Rodada travada.
    if scene.phase == ScenePhase.ACTIVE:
        return RollEffect.NONE
    # 3. Já está na ordem: atualiza na coleta; na entrada reaberta, nada muda.
    for index, participant in enumerate(scene.participants):
        if participant.user_id == user_id:
            if scene.phase != ScenePhase.COLLECTING:
                return RollEffect.NONE
            set_initiative(scene, index, value)
            return RollEffect.UPDATED
    # 4. Sem personagem vinculado: não entra (a interface mostra a dica do /vincular).
    if not characters:
        return RollEffect.NO_CHARACTER
    # 5. Lista cheia.
    if len(scene.participants) >= MAX_PARTICIPANTS:
        return RollEffect.FULL
    # 6. Um personagem, ou um principal entre vários: entra direto.
    chosen = (
        characters[0]
        if len(characters) == 1
        else next((character for character in characters if character.is_default), None)
    )
    if chosen is not None:
        _append_and_place(scene, _character_participant(chosen, user_id), value)
        return RollEffect.JOINED
    # 7. Dois ou mais e nenhum principal: a interface pergunta qual.
    return RollEffect.CHOOSE_CHARACTER


def join_character(scene: Scene, character: Character, value: int) -> bool:
    """Entrada com o personagem escolhido no select (coleta ou entrada reaberta)."""
    if scene.phase == ScenePhase.ACTIVE:
        return False
    if any(p.user_id == character.owner_user_id for p in scene.participants):
        return False
    if len(scene.participants) >= MAX_PARTICIPANTS:
        return False
    _append_and_place(
        scene, _character_participant(character, character.owner_user_id), value
    )
    return True


def _normalize_name(name: str) -> str:
    return " ".join(name.split())


def unique_name(participants: Sequence[Participant], name: str) -> str:
    """Nome sem repetição na ordem: `Goblin`, `Goblin 2`, `Goblin 3` (menor número livre)."""
    base = _normalize_name(name)
    taken = {_normalize_name(participant.name).casefold() for participant in participants}
    if base.casefold() not in taken:
        return base
    number = 2
    while True:
        suffix = f" {number}"
        stem = base
        if len(stem) + len(suffix) > MAX_NAME_LENGTH:
            stem = stem[: MAX_NAME_LENGTH - len(suffix)].rstrip()
        candidate = f"{stem}{suffix}"
        if candidate.casefold() not in taken:
            return candidate
        number += 1


def add_npc(scene: Scene, name: str, initiative: int) -> Participant | None:
    """Acrescenta um NPC já com a iniciativa (rolada em segredo) e o posiciona por ela."""
    if len(scene.participants) >= MAX_PARTICIPANTS:
        return None
    npc = Participant(name=unique_name(scene.participants, name), user_id=None)
    _append_and_place(scene, npc, initiative)
    return npc


def request_reroll(scene: Scene, user_id: int) -> Participant | None:
    """Marca a linha de `user_id` para receber a próxima rolagem dele como iniciativa."""
    for participant in scene.participants:
        if participant.user_id == user_id:
            participant.awaiting_roll_from = user_id
            return participant
    return None


# --------------------------------------------------------------------------- rodada


def start_round(scene: Scene) -> bool:
    """O `▶️`: na coleta, ordena, trava e começa a rodada 1; na entrada reaberta, só a fecha."""
    if scene.phase == ScenePhase.ACTIVE:
        return False
    if not scene.participants:
        raise ValueError("Não há participantes para começar a rodada.")
    if scene.phase == ScenePhase.REOPENED:
        # A rodada segue de onde estava: sem reordenar, sem mexer em rodada nem na vez.
        scene.phase = ScenePhase.ACTIVE
        return True
    scene.participants = sort_participants(scene.participants)
    scene.phase = ScenePhase.ACTIVE
    scene.round_number = 1
    scene.turn_index = 0
    return True


def reopen_collection(scene: Scene) -> bool:
    """O `➕`: reabre a entrada com a rodada em andamento (só a partir da fase `ACTIVE`)."""
    if scene.phase != ScenePhase.ACTIVE:
        return False
    scene.phase = ScenePhase.REOPENED
    return True


def clear_initiative(scene: Scene, index: int) -> None:
    """Zera a iniciativa de uma linha (`[--]`) sem tirá-la do lugar nem mexer na vez."""
    if not 0 <= index < len(scene.participants):
        raise IndexError(f"Posição {index} fora da lista de participantes.")
    participant = scene.participants[index]
    participant.initiative = None
    participant.awaiting_roll_from = None


def _require_active(scene: Scene, action: str) -> None:
    if scene.phase != ScenePhase.ACTIVE:
        raise ValueError(f"A rodada ainda não começou: não dá para {action}.")
    if not scene.participants:
        raise ValueError(f"Não há participantes para {action}.")


def pass_turn(scene: Scene) -> None:
    """O `⏩`: avança o turno (a rodada sobe ao fechar o ciclo). Não mexe em iniciativas."""
    _require_active(scene, "passar o turno")
    state = advance_turn(
        TurnState(turn_index=scene.turn_index, round_number=scene.round_number),
        len(scene.participants),
    )
    scene.turn_index = state.turn_index
    scene.round_number = state.round_number


def back_turn(scene: Scene) -> bool:
    """O `⏪`: volta o turno; `False` (sem mudar nada) se já está no primeiro da rodada 1."""
    _require_active(scene, "voltar o turno")
    if scene.turn_index == 0 and scene.round_number == 1:
        return False
    state = rewind_turn(
        TurnState(turn_index=scene.turn_index, round_number=scene.round_number),
        len(scene.participants),
    )
    scene.turn_index = state.turn_index
    scene.round_number = state.round_number
    return True


def current_participant(scene: Scene) -> Participant | None:
    """Participante da vez; `None` na coleta, com lista vazia ou ponteiro fora da faixa."""
    if scene.phase == ScenePhase.COLLECTING:
        return None
    if 0 <= scene.turn_index < len(scene.participants):
        return scene.participants[scene.turn_index]
    return None


def turn_roller_id(scene: Scene) -> int | None:
    """Quem é mencionado no cabeçalho: o jogador da vez, ou o mestre se for NPC."""
    participant = current_participant(scene)
    if participant is None:
        return None
    return scene.gm_user_id if participant.user_id is None else participant.user_id
