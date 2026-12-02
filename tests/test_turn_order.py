"""Testes da ordem de jogada, da coleta de iniciativas e dos turnos (contrato v4, seção 3.3)."""

from __future__ import annotations

import pytest

from bot.domain.models import (
    MAX_NAME_LENGTH,
    MAX_PARTICIPANTS,
    Character,
    Participant,
    Scene,
    ScenePhase,
)
from bot.domain.turn_order import (
    RollEffect,
    TurnState,
    add_npc,
    advance_turn,
    apply_roll,
    back_turn,
    current_participant,
    format_round,
    clear_initiative,
    join_character,
    move_participant,
    pass_turn,
    remove_participant,
    reopen_collection,
    request_reroll,
    rewind_turn,
    set_initiative,
    sort_participants,
    start_round,
    turn_roller_id,
    unique_name,
)

GM = 99
COLLECTING = ScenePhase.COLLECTING
ACTIVE = ScenePhase.ACTIVE
REOPENED = ScenePhase.REOPENED


def p(
    name: str,
    user_id: int | None = None,
    initiative: int | None = None,
    awaiting: int | None = None,
    character_id: int | None = None,
) -> Participant:
    return Participant(
        name=name,
        user_id=user_id,
        initiative=initiative,
        awaiting_roll_from=awaiting,
        character_id=character_id,
    )


def names(participants: list[Participant]) -> list[str]:
    return [item.name for item in participants]


def inits(scene: Scene) -> list[int | None]:
    return [item.initiative for item in scene.participants]


def scene_of(
    *participants: Participant,
    phase: ScenePhase = ACTIVE,
    turn_index: int = 0,
    round_number: int = 1,
) -> Scene:
    return Scene(
        guild_id=1,
        channel_id=2,
        gm_user_id=GM,
        phase=phase,
        turn_index=turn_index,
        round_number=round_number,
        participants=list(participants),
    )


def three(**kwargs) -> Scene:  # type: ignore[no-untyped-def]
    return scene_of(p("A", 1), p("B", 2), p("C", 3), **kwargs)


def char(
    owner: int, name: str, char_id: int | None = None, is_default: bool = False
) -> Character:
    return Character(
        id=char_id, guild_id=1, owner_user_id=owner, name=name, is_default=is_default
    )


# --------------------------------------------------------------------------- #
# TurnState
# --------------------------------------------------------------------------- #


def test_turn_state_defaults() -> None:
    state = TurnState()
    assert state.turn_index == 0
    assert state.round_number == 1


def test_turn_state_is_frozen() -> None:
    state = TurnState()
    with pytest.raises(Exception):
        state.turn_index = 3  # type: ignore[misc]


# --------------------------------------------------------------------------- #
# RollEffect
# --------------------------------------------------------------------------- #


def test_roll_effect_values() -> None:
    assert RollEffect.NONE == "none"
    assert RollEffect.JOINED == "joined"
    assert RollEffect.UPDATED == "updated"
    assert RollEffect.REROLLED == "rerolled"
    assert RollEffect.CHOOSE_CHARACTER == "choose_character"
    assert RollEffect.FULL == "full"
    assert RollEffect.NO_CHARACTER == "no_character"
    assert len(list(RollEffect)) == 7


def test_roll_effect_has_no_npc_rolled() -> None:
    assert not hasattr(RollEffect, "NPC_ROLLED")
    assert "npc_rolled" not in {item.value for item in RollEffect}


# --------------------------------------------------------------------------- #
# advance_turn
# --------------------------------------------------------------------------- #


def test_advance_middle() -> None:
    assert advance_turn(TurnState(turn_index=0, round_number=1), 3) == TurnState(
        turn_index=1, round_number=1
    )


def test_advance_to_last_keeps_round() -> None:
    assert advance_turn(TurnState(turn_index=1, round_number=4), 3) == TurnState(
        turn_index=2, round_number=4
    )


def test_advance_wraps_and_increments_round() -> None:
    assert advance_turn(TurnState(turn_index=2, round_number=1), 3) == TurnState(
        turn_index=0, round_number=2
    )


def test_advance_single_participant_increments_round_each_time() -> None:
    state = TurnState()
    for expected_round in (2, 3, 4):
        state = advance_turn(state, 1)
        assert state == TurnState(turn_index=0, round_number=expected_round)


def test_advance_out_of_range_goes_to_zero_and_next_round() -> None:
    assert advance_turn(TurnState(turn_index=7, round_number=2), 3) == TurnState(
        turn_index=0, round_number=3
    )


@pytest.mark.parametrize("count", [0, -1])
def test_advance_without_participants_raises(count: int) -> None:
    with pytest.raises(ValueError):
        advance_turn(TurnState(), count)


def test_advance_does_not_mutate_input() -> None:
    state = TurnState(turn_index=1, round_number=1)
    advance_turn(state, 3)
    assert state == TurnState(turn_index=1, round_number=1)


# --------------------------------------------------------------------------- #
# rewind_turn
# --------------------------------------------------------------------------- #


def test_rewind_middle() -> None:
    assert rewind_turn(TurnState(turn_index=2, round_number=3), 3) == TurnState(
        turn_index=1, round_number=3
    )


def test_rewind_first_of_round_goes_to_last_of_previous_round() -> None:
    assert rewind_turn(TurnState(turn_index=0, round_number=3), 4) == TurnState(
        turn_index=3, round_number=2
    )


def test_rewind_first_of_round_one_stays() -> None:
    state = TurnState(turn_index=0, round_number=1)
    assert rewind_turn(state, 4) == TurnState(turn_index=0, round_number=1)


def test_rewind_out_of_range_goes_to_last_same_round() -> None:
    assert rewind_turn(TurnState(turn_index=5, round_number=2), 3) == TurnState(
        turn_index=2, round_number=2
    )
    assert rewind_turn(TurnState(turn_index=3, round_number=1), 3) == TurnState(
        turn_index=2, round_number=1
    )


@pytest.mark.parametrize("count", [0, -2])
def test_rewind_without_participants_raises(count: int) -> None:
    with pytest.raises(ValueError):
        rewind_turn(TurnState(), count)


def test_advance_then_rewind_is_identity() -> None:
    for start in (
        TurnState(turn_index=0, round_number=1),
        TurnState(turn_index=1, round_number=2),
        TurnState(turn_index=2, round_number=5),
    ):
        assert rewind_turn(advance_turn(start, 3), 3) == start


# --------------------------------------------------------------------------- #
# remove_participant
# --------------------------------------------------------------------------- #


def test_remove_before_current_decrements_turn() -> None:
    result, index = remove_participant([p("A"), p("B"), p("C")], 2, 0)
    assert names(result) == ["B", "C"]
    assert index == 1
    assert result[index].name == "C"


def test_remove_after_current_keeps_turn() -> None:
    result, index = remove_participant([p("A"), p("B"), p("C")], 0, 2)
    assert names(result) == ["A", "B"]
    assert index == 0


def test_remove_current_keeps_index() -> None:
    result, index = remove_participant([p("A"), p("B"), p("C")], 1, 1)
    assert names(result) == ["A", "C"]
    assert index == 1
    assert result[index].name == "C"


def test_remove_current_last_wraps_to_zero() -> None:
    result, index = remove_participant([p("A"), p("B"), p("C")], 2, 2)
    assert names(result) == ["A", "B"]
    assert index == 0


def test_remove_only_participant_gives_empty_and_zero() -> None:
    result, index = remove_participant([p("A")], 0, 0)
    assert result == []
    assert index == 0


@pytest.mark.parametrize("position", [3, 10])
def test_remove_out_of_range_raises(position: int) -> None:
    with pytest.raises(IndexError):
        remove_participant([p("A"), p("B"), p("C")], 0, position)


def test_remove_does_not_mutate_input() -> None:
    original = [p("A"), p("B")]
    remove_participant(original, 0, 0)
    assert names(original) == ["A", "B"]


# --------------------------------------------------------------------------- #
# move_participant
# --------------------------------------------------------------------------- #


def test_move_basic_forward() -> None:
    result, _ = move_participant([p("A"), p("B"), p("C"), p("D")], 0, 0, 2)
    assert names(result) == ["B", "C", "A", "D"]


def test_move_basic_backward() -> None:
    result, _ = move_participant([p("A"), p("B"), p("C"), p("D")], 0, 3, 1)
    assert names(result) == ["A", "D", "B", "C"]


def test_move_to_same_position_changes_nothing() -> None:
    result, index = move_participant([p("A"), p("B"), p("C")], 1, 1, 1)
    assert names(result) == ["A", "B", "C"]
    assert index == 1


def test_move_target_is_clamped() -> None:
    result, _ = move_participant([p("A"), p("B"), p("C")], 0, 0, 99)
    assert names(result) == ["B", "C", "A"]
    result, _ = move_participant([p("A"), p("B"), p("C")], 0, 2, -5)
    assert names(result) == ["C", "A", "B"]


@pytest.mark.parametrize("source", [3, 9])
def test_move_source_out_of_range_raises(source: int) -> None:
    with pytest.raises(IndexError):
        move_participant([p("A"), p("B"), p("C")], 0, source, 0)


@pytest.mark.parametrize("turn_index", [0, 1, 2, 3])
@pytest.mark.parametrize("source", [0, 1, 2, 3])
@pytest.mark.parametrize("target", [0, 1, 2, 3])
def test_move_keeps_current_participant_on_turn(turn_index: int, source: int, target: int) -> None:
    original = [p("A"), p("B"), p("C"), p("D")]
    result, index = move_participant(original, turn_index, source, target)
    assert sorted(names(result)) == ["A", "B", "C", "D"]
    assert result[index].name == original[turn_index].name


def test_move_current_participant_itself_follows() -> None:
    result, index = move_participant([p("A"), p("B"), p("C")], 0, 0, 2)
    assert names(result) == ["B", "C", "A"]
    assert result[index].name == "A"
    assert index == 2


def test_move_does_not_mutate_input() -> None:
    original = [p("A"), p("B"), p("C")]
    move_participant(original, 0, 0, 2)
    assert names(original) == ["A", "B", "C"]


# --------------------------------------------------------------------------- #
# format_round
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("number", "expected"),
    [(1, "RODADA #01"), (9, "RODADA #09"), (10, "RODADA #10"), (12, "RODADA #12"),
     (99, "RODADA #99"), (100, "RODADA #100")],
)
def test_format_round(number: int, expected: str) -> None:
    assert format_round(number) == expected


# --------------------------------------------------------------------------- #
# sort_participants
# --------------------------------------------------------------------------- #


def test_sort_is_descending() -> None:
    result = sort_participants([p("A", initiative=3), p("B", initiative=20), p("C", initiative=11)])
    assert names(result) == ["B", "C", "A"]


def test_sort_none_goes_to_the_end() -> None:
    result = sort_participants(
        [p("A"), p("B", initiative=1), p("C"), p("D", initiative=-4), p("E", initiative=0)]
    )
    assert names(result) == ["B", "E", "D", "A", "C"]


def test_sort_is_stable_for_ties() -> None:
    result = sort_participants(
        [p("A", initiative=10), p("B", initiative=15), p("C", initiative=10), p("D", initiative=15)]
    )
    assert names(result) == ["B", "D", "A", "C"]


def test_sort_is_stable_for_none() -> None:
    result = sort_participants([p("X"), p("A", initiative=2), p("Y"), p("Z")])
    assert names(result) == ["A", "X", "Y", "Z"]


def test_sort_empty() -> None:
    assert sort_participants([]) == []


def test_sort_does_not_mutate_input() -> None:
    original = [p("A", initiative=1), p("B", initiative=9), p("C")]
    result = sort_participants(original)
    assert names(original) == ["A", "B", "C"]
    assert result is not original


# --------------------------------------------------------------------------- #
# set_initiative
# --------------------------------------------------------------------------- #


def ranked(phase: ScenePhase = COLLECTING, turn_index: int = 0) -> Scene:
    return scene_of(
        p("A", 1, 16), p("B", 2, 15), p("C", 3, 9), phase=phase, turn_index=turn_index
    )


def test_set_initiative_moves_to_front() -> None:
    scene = ranked()
    assert set_initiative(scene, 2, 20) == 0
    assert names(scene.participants) == ["C", "A", "B"]
    assert inits(scene) == [20, 16, 15]


def test_set_initiative_tie_goes_after_existing() -> None:
    scene = ranked()
    assert set_initiative(scene, 1, 16) == 1
    assert names(scene.participants) == ["A", "B", "C"]
    assert inits(scene) == [16, 16, 9]


def test_set_initiative_to_lowest_goes_to_end() -> None:
    scene = ranked()
    assert set_initiative(scene, 0, 3) == 2
    assert names(scene.participants) == ["B", "C", "A"]
    assert inits(scene) == [15, 9, 3]


def test_set_initiative_tie_with_later_ones_goes_after_equal() -> None:
    scene = scene_of(p("A", 1, 10), p("B", 2, 10), p("C", 3, 5), phase=COLLECTING)
    assert set_initiative(scene, 2, 10) == 2
    assert names(scene.participants) == ["A", "B", "C"]


def test_set_initiative_in_the_middle() -> None:
    scene = scene_of(p("A", 1, 20), p("B", 2, 10), p("C", 3, 5), p("D", 4, 1), phase=COLLECTING)
    assert set_initiative(scene, 3, 7) == 2
    assert names(scene.participants) == ["A", "B", "D", "C"]


def test_set_initiative_goes_before_participants_without_initiative() -> None:
    scene = scene_of(p("A", 1, 10), p("Goblin", None, awaiting=GM), phase=COLLECTING)
    scene.participants.append(p("B", 2))
    assert set_initiative(scene, 2, 1) == 1
    assert names(scene.participants) == ["A", "B", "Goblin"]


def test_set_initiative_when_all_others_are_none_goes_first() -> None:
    scene = scene_of(p("A", 1), p("B", 2), p("C", 3, 4), phase=COLLECTING)
    assert set_initiative(scene, 2, -10) == 0
    assert names(scene.participants) == ["C", "A", "B"]


def test_set_initiative_keeps_relative_order_of_others() -> None:
    # B foi levado à mão para o fim (como no /posicao); mexer em D não desfaz isso.
    scene = scene_of(p("A", 1, 5), p("C", 3, 20), p("B", 2, 30), p("D", 4, 1), phase=ACTIVE)
    set_initiative(scene, 3, 25)
    # D (25) entra antes do primeiro dos demais com initiative < 25: A (5).
    assert names(scene.participants) == ["D", "A", "C", "B"]


def test_set_initiative_clears_awaiting_roll_from() -> None:
    scene = scene_of(p("A", 1, 10, awaiting=1), p("B", 2, 5), phase=COLLECTING)
    set_initiative(scene, 0, 12)
    assert scene.participants[0].awaiting_roll_from is None


def test_set_initiative_does_not_clear_awaiting_of_others() -> None:
    scene = scene_of(p("A", 1, 10), p("Goblin", None, awaiting=GM), phase=COLLECTING)
    set_initiative(scene, 0, 12)
    assert scene.participants[1].awaiting_roll_from == GM


@pytest.mark.parametrize("index", [3, 10])
def test_set_initiative_out_of_range_raises(index: int) -> None:
    scene = ranked()
    with pytest.raises(IndexError):
        set_initiative(scene, index, 5)


def test_set_initiative_out_of_range_changes_nothing() -> None:
    scene = ranked()
    before = scene.model_dump()
    with pytest.raises(IndexError):
        set_initiative(scene, 3, 5)
    assert scene.model_dump() == before


def test_set_initiative_in_collecting_keeps_turn_index_zero() -> None:
    scene = ranked(phase=COLLECTING)
    set_initiative(scene, 2, 20)
    assert scene.turn_index == 0
    set_initiative(scene, 0, 1)
    assert scene.turn_index == 0


def test_set_initiative_in_active_follows_who_is_on_turn() -> None:
    scene = ranked(phase=ACTIVE, turn_index=1)  # B na vez
    new_index = set_initiative(scene, 2, 20)  # C vai para a frente
    assert new_index == 0
    assert names(scene.participants) == ["C", "A", "B"]
    assert scene.participants[scene.turn_index].name == "B"
    assert scene.turn_index == 2


def test_set_initiative_in_active_follows_the_participant_on_turn_when_it_moves() -> None:
    scene = ranked(phase=ACTIVE, turn_index=0)  # A na vez
    new_index = set_initiative(scene, 0, 3)  # A vai para o fim
    assert new_index == 2
    assert names(scene.participants) == ["B", "C", "A"]
    assert scene.turn_index == 2
    assert scene.participants[scene.turn_index].name == "A"


def test_set_initiative_in_active_keeps_pointer_when_unaffected() -> None:
    scene = ranked(phase=ACTIVE, turn_index=0)  # A na vez
    set_initiative(scene, 2, 10)  # C (9 -> 10): fica depois de B, antes de ninguém
    assert names(scene.participants) == ["A", "B", "C"]
    assert scene.turn_index == 0


def test_set_initiative_does_not_change_phase_or_round() -> None:
    scene = ranked(phase=ACTIVE, turn_index=1)
    scene.round_number = 4
    set_initiative(scene, 2, 20)
    assert scene.phase is ACTIVE
    assert scene.round_number == 4


# --------------------------------------------------------------------------- #
# apply_roll: passos individuais
# --------------------------------------------------------------------------- #


def test_apply_roll_step1_awaiting_player_is_rerolled_in_active() -> None:
    scene = scene_of(p("A", 1, 16, awaiting=1), p("B", 2, 15), phase=ACTIVE)
    assert apply_roll(scene, 1, 4, [char(1, "A")]) is RollEffect.REROLLED
    assert names(scene.participants) == ["B", "A"]
    assert inits(scene) == [15, 4]
    assert scene.participants[1].awaiting_roll_from is None


def test_apply_roll_step1_awaiting_player_is_rerolled_in_collecting() -> None:
    scene = scene_of(p("A", 1, 16, awaiting=1), p("B", 2, 15), phase=COLLECTING)
    assert apply_roll(scene, 1, 4, []) is RollEffect.REROLLED
    assert names(scene.participants) == ["B", "A"]
    assert inits(scene) == [15, 4]


def test_apply_roll_step1_returns_rerolled_for_any_awaiting_row() -> None:
    # Na v4.1 não existe mais NPC_ROLLED: o passo 1 devolve sempre REROLLED.
    scene = scene_of(p("A", 1, 10), p("Goblin", None, None, awaiting=GM), phase=ACTIVE)
    assert apply_roll(scene, GM, 18, []) is RollEffect.REROLLED
    assert names(scene.participants) == ["Goblin", "A"]
    assert scene.participants[0].initiative == 18
    assert scene.participants[0].awaiting_roll_from is None


def test_apply_roll_step1_touches_only_the_first_awaiting() -> None:
    scene = scene_of(
        p("G1", None, None, awaiting=GM), p("G2", None, None, awaiting=GM), phase=COLLECTING
    )
    assert apply_roll(scene, GM, 12, []) is RollEffect.REROLLED
    assert scene.participants[0].name == "G1"
    assert scene.participants[0].initiative == 12
    assert scene.participants[0].awaiting_roll_from is None
    assert scene.participants[1].initiative is None
    assert scene.participants[1].awaiting_roll_from == GM


def test_apply_roll_step1_wins_over_active_lock() -> None:
    scene = scene_of(p("A", 1, 5, awaiting=1), phase=ACTIVE)
    assert apply_roll(scene, 1, 9, []) is RollEffect.REROLLED
    assert scene.participants[0].initiative == 9


def test_apply_roll_step1_wins_over_update_in_collecting() -> None:
    scene = scene_of(p("A", 1, 5, awaiting=1), phase=COLLECTING)
    assert apply_roll(scene, 1, 9, [char(1, "A")]) is RollEffect.REROLLED


def test_apply_roll_active_without_awaiting_is_none_and_scene_identical() -> None:
    scene = three(phase=ACTIVE)
    before = scene.model_dump()
    assert apply_roll(scene, 1, 17, [char(1, "A")]) is RollEffect.NONE
    assert apply_roll(scene, 55, 17, [char(55, "Z")]) is RollEffect.NONE
    assert apply_roll(scene, GM, 17, []) is RollEffect.NONE
    assert scene.model_dump() == before


def test_apply_roll_collecting_existing_player_is_updated() -> None:
    scene = scene_of(p("A", 1, 16), p("B", 2, 15), phase=COLLECTING)
    assert apply_roll(scene, 2, 20, [char(2, "B")]) is RollEffect.UPDATED
    assert names(scene.participants) == ["B", "A"]
    assert inits(scene) == [20, 16]


def test_apply_roll_collecting_existing_player_updated_even_without_characters_list() -> None:
    scene = scene_of(p("A", 1, 16), phase=COLLECTING)
    assert apply_roll(scene, 1, 3, []) is RollEffect.UPDATED
    assert scene.participants[0].initiative == 3


def test_apply_roll_collecting_no_characters_is_no_character() -> None:
    scene = scene_of(p("A", 1, 16), phase=COLLECTING)
    before = scene.model_dump()
    assert apply_roll(scene, 7, 20, []) is RollEffect.NO_CHARACTER
    assert scene.model_dump() == before


def test_apply_roll_collecting_full_list() -> None:
    scene = scene_of(
        *[p(f"P{i}", 1000 + i, i) for i in range(MAX_PARTICIPANTS)], phase=COLLECTING
    )
    before = scene.model_dump()
    assert apply_roll(scene, 7, 20, [char(7, "Z", 1)]) is RollEffect.FULL
    assert scene.model_dump() == before


def test_apply_roll_full_list_without_characters_is_no_character() -> None:
    # Passo 4 (sem personagens) vem antes do passo 5 (lista cheia).
    scene = scene_of(
        *[p(f"P{i}", 1000 + i, i) for i in range(MAX_PARTICIPANTS)], phase=COLLECTING
    )
    before = scene.model_dump()
    assert apply_roll(scene, 7, 20, []) is RollEffect.NO_CHARACTER
    assert scene.model_dump() == before


def test_apply_roll_full_list_existing_player_still_updates() -> None:
    scene = scene_of(
        *[p(f"P{i}", 1000 + i, i) for i in range(MAX_PARTICIPANTS)], phase=COLLECTING
    )
    assert apply_roll(scene, 1003, 99, []) is RollEffect.UPDATED
    assert scene.participants[0].name == "P3"
    assert len(scene.participants) == MAX_PARTICIPANTS


def test_apply_roll_full_list_awaiting_still_works() -> None:
    participants = [p(f"P{i}", 1000 + i, i) for i in range(MAX_PARTICIPANTS - 1)]
    participants.append(p("Goblin", None, None, awaiting=GM))
    scene = scene_of(*participants, phase=COLLECTING)
    assert apply_roll(scene, GM, 50, []) is RollEffect.REROLLED
    assert scene.participants[0].name == "Goblin"


def test_apply_roll_single_character_joins() -> None:
    scene = scene_of(phase=COLLECTING)
    assert apply_roll(scene, 5, 16, [char(5, "Olivia", 77)]) is RollEffect.JOINED
    assert len(scene.participants) == 1
    joined = scene.participants[0]
    assert joined.name == "Olivia"
    assert joined.user_id == 5
    assert joined.character_id == 77
    assert joined.initiative == 16
    assert joined.awaiting_roll_from is None
    assert scene.turn_index == 0
    assert scene.phase is COLLECTING


def test_apply_roll_join_is_positioned_by_initiative() -> None:
    scene = scene_of(p("A", 1, 16), p("B", 2, 9), phase=COLLECTING)
    assert apply_roll(scene, 3, 12, [char(3, "C", 1)]) is RollEffect.JOINED
    assert names(scene.participants) == ["A", "C", "B"]


def test_apply_roll_two_characters_asks_to_choose_without_changes() -> None:
    scene = scene_of(p("A", 1, 16), phase=COLLECTING)
    before = scene.model_dump()
    effect = apply_roll(scene, 5, 12, [char(5, "Um", 1), char(5, "Dois", 2)])
    assert effect is RollEffect.CHOOSE_CHARACTER
    assert scene.model_dump() == before


# --------------------------------------------------------------------------- #
# apply_roll: personagem principal (v4.1, passos 6 e 7)
# --------------------------------------------------------------------------- #


def test_apply_roll_two_characters_with_default_joins_with_the_default() -> None:
    scene = scene_of(p("A", 1, 16), phase=COLLECTING)
    mine = [char(5, "Um", 1), char(5, "Dois", 2, is_default=True)]
    assert apply_roll(scene, 5, 20, mine) is RollEffect.JOINED
    assert names(scene.participants) == ["Dois", "A"]
    joined = scene.participants[0]
    assert joined.user_id == 5
    assert joined.character_id == 2
    assert joined.initiative == 20
    assert joined.awaiting_roll_from is None
    assert scene.turn_index == 0
    assert scene.phase is COLLECTING


def test_apply_roll_two_characters_without_default_asks_to_choose() -> None:
    scene = scene_of(p("A", 1, 16), phase=COLLECTING)
    before = scene.model_dump()
    mine = [char(5, "Um", 1), char(5, "Dois", 2)]
    assert apply_roll(scene, 5, 20, mine) is RollEffect.CHOOSE_CHARACTER
    assert scene.model_dump() == before


def test_apply_roll_single_character_without_is_default_joins() -> None:
    scene = scene_of(phase=COLLECTING)
    assert apply_roll(scene, 5, 7, [char(5, "Unico", 9)]) is RollEffect.JOINED
    assert scene.participants[0].name == "Unico"
    assert scene.participants[0].character_id == 9


def test_apply_roll_single_character_marked_default_joins() -> None:
    scene = scene_of(phase=COLLECTING)
    assert apply_roll(scene, 5, 7, [char(5, "Unico", 9, is_default=True)]) is RollEffect.JOINED
    assert scene.participants[0].character_id == 9


def test_apply_roll_with_two_marked_default_uses_the_first_marked() -> None:
    scene = scene_of(phase=COLLECTING)
    mine = [
        char(5, "Um", 1),
        char(5, "Dois", 2, is_default=True),
        char(5, "Tres", 3, is_default=True),
    ]
    assert apply_roll(scene, 5, 12, mine) is RollEffect.JOINED
    assert scene.participants[0].name == "Dois"
    assert scene.participants[0].character_id == 2


def test_apply_roll_default_does_not_apply_when_active() -> None:
    scene = scene_of(p("A", 1, 16), phase=ACTIVE)
    before = scene.model_dump()
    mine = [char(5, "Um", 1), char(5, "Dois", 2, is_default=True)]
    assert apply_roll(scene, 5, 20, mine) is RollEffect.NONE
    assert scene.model_dump() == before


def test_apply_roll_default_with_full_list_is_full() -> None:
    scene = scene_of(
        *[p(f"P{i}", 1000 + i, i) for i in range(MAX_PARTICIPANTS)], phase=COLLECTING
    )
    before = scene.model_dump()
    mine = [char(5, "Um", 1), char(5, "Dois", 2, is_default=True)]
    assert apply_roll(scene, 5, 20, mine) is RollEffect.FULL
    assert scene.model_dump() == before


def test_apply_roll_default_already_in_order_updates() -> None:
    scene = scene_of(p("Dois", 5, 3, character_id=2), p("A", 1, 16), phase=COLLECTING)
    mine = [char(5, "Um", 1), char(5, "Dois", 2, is_default=True)]
    assert apply_roll(scene, 5, 20, mine) is RollEffect.UPDATED
    assert len(scene.participants) == 2
    assert scene.participants[0].name == "Dois"
    assert scene.participants[0].initiative == 20


# --------------------------------------------------------------------------- #
# unique_name (v4.1)
# --------------------------------------------------------------------------- #


def test_unique_name_empty_list_keeps_name() -> None:
    assert unique_name([], "Goblin") == "Goblin"


def test_unique_name_second_gets_two() -> None:
    assert unique_name([p("Goblin")], "Goblin") == "Goblin 2"


def test_unique_name_third_gets_three() -> None:
    assert unique_name([p("Goblin"), p("Goblin 2")], "Goblin") == "Goblin 3"


def test_unique_name_uses_smallest_free_number() -> None:
    assert unique_name([p("Goblin"), p("Goblin 3")], "Goblin") == "Goblin 2"


def test_unique_name_is_case_insensitive_and_keeps_given_case() -> None:
    assert unique_name([p("goblin")], "GOBLIN") == "GOBLIN 2"


def test_unique_name_normalizes_extra_spaces() -> None:
    assert unique_name([], "  Goblin   Rei  ") == "Goblin Rei"
    assert unique_name([p("Goblin Rei")], "  Goblin   Rei  ") == "Goblin Rei 2"
    assert unique_name([p("  goblin  rei ")], "Goblin Rei") == "Goblin Rei 2"


def test_unique_name_collides_with_player_name() -> None:
    assert unique_name([p("Olivia", 1, 10)], "Olivia") == "Olivia 2"


def test_unique_name_different_name_is_untouched() -> None:
    assert unique_name([p("Goblin")], "Orc") == "Orc"


def test_unique_name_of_80_chars_still_fits_and_ends_with_the_number() -> None:
    base = "x" * MAX_NAME_LENGTH
    result = unique_name([p(base)], base)
    assert len(result) <= MAX_NAME_LENGTH
    assert result.endswith(" 2")
    assert result.startswith("x")


def test_unique_name_of_80_chars_third_one_gets_three() -> None:
    base = "x" * MAX_NAME_LENGTH
    taken = [p(base)] + [p(unique_name([p(base)], base))]
    result = unique_name(taken, base)
    assert len(result) <= MAX_NAME_LENGTH
    assert result.endswith(" 3")


def test_unique_name_shortening_rstrips_base() -> None:
    # A base de 80 caracteres termina em espaço depois de cortada: o rstrip evita "x  2".
    base = "x" * 77 + " yy"
    assert len(base) == MAX_NAME_LENGTH
    result = unique_name([p(base)], base)
    assert len(result) <= MAX_NAME_LENGTH
    assert result.endswith(" 2")
    assert "  " not in result


def test_unique_name_does_not_mutate_list() -> None:
    participants = [p("Goblin"), p("Goblin 2")]
    unique_name(participants, "Goblin")
    assert names(participants) == ["Goblin", "Goblin 2"]


# --------------------------------------------------------------------------- #
# apply_roll: fluxos completos
# --------------------------------------------------------------------------- #


class TestOpenCollectionFlow:
    def test_players_join_as_they_roll_in_descending_order(self) -> None:
        scene = scene_of(phase=COLLECTING)
        chars = {1: char(1, "Olivia", 11), 2: char(2, "Ethan", 12), 3: char(3, "Noah", 13)}
        assert apply_roll(scene, 2, 15, [chars[2]]) is RollEffect.JOINED
        assert apply_roll(scene, 1, 16, [chars[1]]) is RollEffect.JOINED
        assert apply_roll(scene, 3, 8, [chars[3]]) is RollEffect.JOINED
        assert names(scene.participants) == ["Olivia", "Ethan", "Noah"]
        assert inits(scene) == [16, 15, 8]

    def test_rolling_again_updates_and_reorders(self) -> None:
        scene = scene_of(phase=COLLECTING)
        chars = {1: char(1, "Olivia", 11), 2: char(2, "Ethan", 12)}
        apply_roll(scene, 1, 16, [chars[1]])
        apply_roll(scene, 2, 15, [chars[2]])
        assert apply_roll(scene, 2, 18, [chars[2]]) is RollEffect.UPDATED
        assert names(scene.participants) == ["Ethan", "Olivia"]
        assert inits(scene) == [18, 16]
        assert apply_roll(scene, 2, 2, [chars[2]]) is RollEffect.UPDATED
        assert names(scene.participants) == ["Olivia", "Ethan"]
        assert inits(scene) == [16, 2]
        assert len(scene.participants) == 2

    def test_player_without_linked_character_does_not_enter(self) -> None:
        scene = scene_of(p("A", 1, 10), phase=COLLECTING)
        before = scene.model_dump()
        assert apply_roll(scene, 42, 20, []) is RollEffect.NO_CHARACTER
        assert scene.model_dump() == before

    def test_two_characters_choose_then_join(self) -> None:
        scene = scene_of(p("A", 1, 10), phase=COLLECTING)
        mine = [char(5, "Um", 1), char(5, "Dois", 2)]
        before = scene.model_dump()
        assert apply_roll(scene, 5, 14, mine) is RollEffect.CHOOSE_CHARACTER
        assert scene.model_dump() == before
        assert join_character(scene, mine[1], 14) is True
        assert names(scene.participants) == ["Dois", "A"]
        assert scene.participants[0].user_id == 5
        assert scene.participants[0].character_id == 2
        assert scene.participants[0].initiative == 14
        # Já está na ordem: rolar de novo atualiza em vez de perguntar outra vez.
        assert apply_roll(scene, 5, 3, mine) is RollEffect.UPDATED
        assert names(scene.participants) == ["A", "Dois"]

    def test_full_list_blocks_new_players(self) -> None:
        scene = scene_of(
            *[p(f"P{i}", 1000 + i, i) for i in range(MAX_PARTICIPANTS)], phase=COLLECTING
        )
        before = scene.model_dump()
        assert apply_roll(scene, 7, 50, [char(7, "Novo", 1)]) is RollEffect.FULL
        assert apply_roll(scene, 8, 50, [char(8, "A", 1), char(8, "B", 2)]) is RollEffect.FULL
        assert scene.model_dump() == before

    def test_start_round_sorts_and_locks_what_was_collected(self) -> None:
        scene = scene_of(phase=COLLECTING)
        for user_id, value in ((1, 5), (2, 20), (3, 12)):
            apply_roll(scene, user_id, value, [char(user_id, f"J{user_id}", user_id)])
        assert start_round(scene) is True
        assert names(scene.participants) == ["J2", "J3", "J1"]
        assert scene.phase is ACTIVE
        assert apply_roll(scene, 1, 99, [char(1, "J1", 1)]) is RollEffect.NONE
        assert inits(scene) == [20, 12, 5]


class TestLockedRound:
    def test_rolls_of_anyone_do_nothing_and_scene_is_identical(self) -> None:
        scene = scene_of(p("A", 1, 16), p("B", 2, 15), p("Goblin", None, 3), phase=ACTIVE)
        scene.round_number = 3
        scene.turn_index = 1
        before = scene.model_dump()
        for user_id in (1, 2, GM, 500):
            assert apply_roll(scene, user_id, 18, [char(user_id, "X", 1)]) is RollEffect.NONE
            assert scene.model_dump() == before

    def test_started_round_ignores_players_on_and_off_the_order(self) -> None:
        scene = scene_of(phase=COLLECTING)
        apply_roll(scene, 1, 10, [char(1, "A", 1)])
        assert start_round(scene) is True
        before = scene.model_dump()
        assert apply_roll(scene, 1, 20, [char(1, "A", 1)]) is RollEffect.NONE
        assert apply_roll(scene, 2, 20, [char(2, "B", 2)]) is RollEffect.NONE
        assert apply_roll(scene, 3, 20, []) is RollEffect.NONE
        assert scene.model_dump() == before


class TestIsolatedReroll:
    def make(self) -> Scene:
        return scene_of(
            p("A", 1, 16), p("B", 2, 15), p("C", 3, 9), p("Goblin", None, 4),
            phase=ACTIVE, turn_index=1, round_number=2,
        )

    def test_other_rolls_do_not_consume_or_change_anything(self) -> None:
        scene = self.make()
        assert request_reroll(scene, 1) is scene.participants[0]
        before = scene.model_dump()
        for user_id in (2, 3, GM):
            assert apply_roll(scene, user_id, 19, [char(user_id, "X", 1)]) is RollEffect.NONE
            assert scene.model_dump() == before

    def test_target_roll_is_rerolled_and_only_their_initiative_changes(self) -> None:
        scene = self.make()
        request_reroll(scene, 1)
        assert apply_roll(scene, 1, 5, [char(1, "A", 1)]) is RollEffect.REROLLED
        # 5 entra antes do primeiro dos demais com iniciativa menor: o Goblin (4).
        assert names(scene.participants) == ["B", "C", "A", "Goblin"]
        by_name = {item.name: item for item in scene.participants}
        assert by_name["A"].initiative == 5
        assert by_name["A"].awaiting_roll_from is None
        assert by_name["B"].initiative == 15
        assert by_name["C"].initiative == 9
        assert by_name["Goblin"].initiative == 4
        assert scene.round_number == 2

    def test_target_is_repositioned(self) -> None:
        scene = self.make()
        request_reroll(scene, 1)
        apply_roll(scene, 1, 12, [])
        # 12 entra antes de C (9), depois de B (15).
        assert names(scene.participants) == ["B", "A", "C", "Goblin"]
        assert scene.participants[scene.turn_index].name == "B"

    def test_next_roll_of_target_is_none_again(self) -> None:
        scene = self.make()
        request_reroll(scene, 1)
        assert apply_roll(scene, 1, 12, []) is RollEffect.REROLLED
        before = scene.model_dump()
        assert apply_roll(scene, 1, 20, [char(1, "A", 1)]) is RollEffect.NONE
        assert scene.model_dump() == before

    def test_reroll_during_collection(self) -> None:
        scene = scene_of(p("A", 1, 16), p("B", 2, 15), phase=COLLECTING)
        request_reroll(scene, 2)
        assert apply_roll(scene, 2, 20, [char(2, "B", 1)]) is RollEffect.REROLLED
        assert names(scene.participants) == ["B", "A"]
        assert scene.participants[0].awaiting_roll_from is None

    def test_two_players_awaiting_each_get_their_own_roll(self) -> None:
        scene = self.make()
        request_reroll(scene, 1)
        request_reroll(scene, 3)
        assert apply_roll(scene, 3, 30, []) is RollEffect.REROLLED
        assert scene.participants[0].name == "C"
        assert scene.participants[0].initiative == 30
        a = next(item for item in scene.participants if item.name == "A")
        assert a.awaiting_roll_from == 1
        assert a.initiative == 16
        assert apply_roll(scene, 1, 2, []) is RollEffect.REROLLED


class TestNpcFlow:
    """v4.1: o NPC entra já com a iniciativa rolada em segredo e já posicionado."""

    def test_npc_added_in_collecting_is_positioned_by_initiative(self) -> None:
        scene = scene_of(p("A", 1, 16), p("B", 2, 10), phase=COLLECTING)
        npc = add_npc(scene, "Goblin", 12)
        assert npc is not None
        assert names(scene.participants) == ["A", "Goblin", "B"]
        assert scene.participants[1] is npc
        assert npc.initiative == 12
        assert npc.awaiting_roll_from is None
        assert npc.user_id is None
        assert npc.character_id is None
        assert scene.turn_index == 0
        assert scene.phase is COLLECTING

    def test_npc_with_highest_initiative_goes_first_in_collecting(self) -> None:
        scene = scene_of(p("A", 1, 16), p("B", 2, 10), phase=COLLECTING)
        add_npc(scene, "Goblin", 30)
        assert names(scene.participants) == ["Goblin", "A", "B"]
        assert scene.turn_index == 0

    def test_npc_with_lowest_initiative_goes_last(self) -> None:
        scene = scene_of(p("A", 1, 16), p("B", 2, 10), phase=COLLECTING)
        add_npc(scene, "Goblin", 1)
        assert names(scene.participants) == ["A", "B", "Goblin"]

    def test_npc_tie_goes_after_who_already_had_the_value(self) -> None:
        scene = scene_of(p("A", 1, 16), p("B", 2, 10), phase=COLLECTING)
        add_npc(scene, "Goblin", 10)
        assert names(scene.participants) == ["A", "B", "Goblin"]

    def test_npc_added_in_active_is_positioned_and_turn_stays_with_who_was(self) -> None:
        scene = scene_of(p("A", 1, 16), p("B", 2, 10), p("C", 3, 4), phase=ACTIVE, turn_index=2)
        npc = add_npc(scene, "Goblin", 12)
        assert npc is not None
        assert names(scene.participants) == ["A", "Goblin", "B", "C"]
        assert scene.participants[1] is npc
        assert npc.initiative == 12
        assert scene.participants[scene.turn_index].name == "C"
        assert scene.turn_index == 3
        assert scene.phase is ACTIVE

    def test_npc_added_in_active_ahead_of_everyone_keeps_the_current_turn(self) -> None:
        scene = scene_of(p("A", 1, 16), p("B", 2, 10), phase=ACTIVE, turn_index=1)
        add_npc(scene, "Goblin", 30)
        assert names(scene.participants) == ["Goblin", "A", "B"]
        assert scene.participants[scene.turn_index].name == "B"

    def test_npc_added_in_active_at_the_end_keeps_turn_index(self) -> None:
        scene = scene_of(p("A", 1, 16), p("B", 2, 10), phase=ACTIVE, turn_index=1)
        add_npc(scene, "Goblin", 2)
        assert names(scene.participants) == ["A", "B", "Goblin"]
        assert scene.turn_index == 1

    def test_add_npc_never_uses_awaiting_roll_from(self) -> None:
        for phase in (COLLECTING, ACTIVE):
            scene = scene_of(p("A", 1, 16), phase=phase)
            npc = add_npc(scene, "Goblin", 5)
            assert npc is not None
            assert all(item.awaiting_roll_from is None for item in scene.participants)

    def test_gm_roll_afterwards_does_nothing_to_the_npc_in_active(self) -> None:
        scene = scene_of(p("A", 1, 16), phase=ACTIVE)
        add_npc(scene, "Goblin", 5)
        before = scene.model_dump()
        assert apply_roll(scene, GM, 20, []) is RollEffect.NONE
        assert apply_roll(scene, 1, 20, [char(1, "A", 1)]) is RollEffect.NONE
        assert scene.model_dump() == before

    def test_gm_roll_afterwards_does_nothing_to_the_npc_in_collecting(self) -> None:
        scene = scene_of(p("A", 1, 16), phase=COLLECTING)
        add_npc(scene, "Goblin", 5)
        before = scene.model_dump()
        # O mestre não tem personagem vinculado: na coleta isso é NO_CHARACTER (a interface
        # esconde a dica para o mestre da ordem); em todo caso, a cena não muda.
        assert apply_roll(scene, GM, 20, []) is RollEffect.NO_CHARACTER
        assert scene.model_dump() == before

    def test_two_npcs_with_same_name_get_a_number(self) -> None:
        scene = scene_of(p("A", 1, 10), phase=ACTIVE)
        first = add_npc(scene, "Goblin", 15)
        second = add_npc(scene, "Goblin", 3)
        third = add_npc(scene, "goblin", 12)
        assert first is not None and second is not None and third is not None
        assert (first.name, second.name, third.name) == ("Goblin", "Goblin 2", "goblin 3")
        assert names(scene.participants) == ["Goblin", "goblin 3", "A", "Goblin 2"]
        assert inits(scene) == [15, 12, 10, 3]

    def test_npc_with_the_name_of_a_player_gets_a_number(self) -> None:
        scene = scene_of(p("Olivia", 1, 16), phase=COLLECTING)
        npc = add_npc(scene, "Olivia", 5)
        assert npc is not None
        assert npc.name == "Olivia 2"

    def test_add_npc_normalizes_the_name(self) -> None:
        scene = scene_of(phase=COLLECTING)
        npc = add_npc(scene, "  Goblin   Rei ", 5)
        assert npc is not None
        assert npc.name == "Goblin Rei"

    def test_add_npc_full_list_returns_none_and_changes_nothing(self) -> None:
        scene = scene_of(*[p(f"P{i}", 1000 + i, i) for i in range(MAX_PARTICIPANTS)])
        before = scene.model_dump()
        assert add_npc(scene, "Goblin", GM) is None
        assert scene.model_dump() == before

    def test_add_npc_full_list_in_collecting_returns_none(self) -> None:
        scene = scene_of(
            *[p(f"P{i}", 1000 + i, i) for i in range(MAX_PARTICIPANTS)], phase=COLLECTING
        )
        before = scene.model_dump()
        assert add_npc(scene, "Goblin", 50) is None
        assert scene.model_dump() == before

    def test_add_npc_keeps_who_is_on_turn(self) -> None:
        scene = three(turn_index=2)
        add_npc(scene, "Goblin", 7)
        assert scene.participants[scene.turn_index].name == "C"

    def test_gm_who_is_also_a_player_keeps_updating_own_row_after_adding_npc(self) -> None:
        scene = scene_of(p("Mestre", GM, 8), phase=COLLECTING)
        add_npc(scene, "Goblin", 20)
        assert names(scene.participants) == ["Goblin", "Mestre"]
        assert apply_roll(scene, GM, 2, []) is RollEffect.UPDATED
        assert names(scene.participants) == ["Goblin", "Mestre"]
        assert scene.participants[1].initiative == 2


# --------------------------------------------------------------------------- #
# join_character
# --------------------------------------------------------------------------- #


def test_join_character_adds_and_positions() -> None:
    scene = scene_of(p("A", 1, 16), p("B", 2, 9), phase=COLLECTING)
    assert join_character(scene, char(3, "Noah", 33), 12) is True
    assert names(scene.participants) == ["A", "Noah", "B"]
    noah = scene.participants[1]
    assert (noah.user_id, noah.character_id, noah.initiative) == (3, 33, 12)
    assert noah.awaiting_roll_from is None


def test_join_character_false_when_not_collecting() -> None:
    scene = scene_of(p("A", 1, 16), phase=ACTIVE)
    before = scene.model_dump()
    assert join_character(scene, char(3, "Noah", 33), 12) is False
    assert scene.model_dump() == before


def test_join_character_false_when_owner_already_in_order() -> None:
    scene = scene_of(p("A", 3, 16), phase=COLLECTING)
    before = scene.model_dump()
    assert join_character(scene, char(3, "Outro", 34), 12) is False
    assert scene.model_dump() == before


def test_join_character_false_when_full() -> None:
    scene = scene_of(
        *[p(f"P{i}", 1000 + i, i) for i in range(MAX_PARTICIPANTS)], phase=COLLECTING
    )
    before = scene.model_dump()
    assert join_character(scene, char(3, "Noah", 33), 12) is False
    assert scene.model_dump() == before


# --------------------------------------------------------------------------- #
# request_reroll
# --------------------------------------------------------------------------- #


def test_request_reroll_marks_first_participant_of_user() -> None:
    scene = three()
    scene.participants[1].initiative = 14
    result = request_reroll(scene, 2)
    assert result is scene.participants[1]
    assert result is not None
    assert result.awaiting_roll_from == 2
    assert result.initiative == 14  # a iniciativa antiga continua à mostra
    assert scene.participants[0].awaiting_roll_from is None
    assert scene.participants[2].awaiting_roll_from is None


def test_request_reroll_works_in_both_phases() -> None:
    for phase in (COLLECTING, ACTIVE):
        scene = three(phase=phase)
        result = request_reroll(scene, 3)
        assert result is not None
        assert result.name == "C"
        assert result.awaiting_roll_from == 3


def test_request_reroll_player_outside_order_is_none() -> None:
    scene = three()
    before = scene.model_dump()
    assert request_reroll(scene, 77) is None
    assert scene.model_dump() == before


def test_request_reroll_ignores_npcs() -> None:
    scene = scene_of(p("Goblin", None, 5), p("A", 1, 2))
    assert request_reroll(scene, GM) is None


def test_request_reroll_picks_first_when_user_has_two_rows() -> None:
    scene = scene_of(p("A1", 1, 5), p("A2", 1, 3))
    result = request_reroll(scene, 1)
    assert result is not None and result.name == "A1"
    assert scene.participants[1].awaiting_roll_from is None


# --------------------------------------------------------------------------- #
# start_round
# --------------------------------------------------------------------------- #


def test_start_round_sorts_locks_and_resets_pointers() -> None:
    scene = scene_of(
        p("A", 1, 5), p("B", 2, 20), p("Goblin", None, None, awaiting=GM), p("C", 3, 12),
        phase=COLLECTING, turn_index=3, round_number=4,
    )
    assert start_round(scene) is True
    assert names(scene.participants) == ["B", "C", "A", "Goblin"]
    assert scene.phase is ACTIVE
    assert scene.round_number == 1
    assert scene.turn_index == 0


def test_start_round_does_not_touch_initiatives_or_awaiting() -> None:
    scene = scene_of(
        p("A", 1, 5, awaiting=1), p("Goblin", None, None, awaiting=GM), phase=COLLECTING
    )
    start_round(scene)
    by_name = {item.name: item for item in scene.participants}
    assert by_name["A"].initiative == 5
    assert by_name["A"].awaiting_roll_from == 1
    assert by_name["Goblin"].initiative is None
    assert by_name["Goblin"].awaiting_roll_from == GM


def test_start_round_false_when_already_active_and_nothing_changes() -> None:
    scene = scene_of(p("A", 1, 5), p("B", 2, 20), phase=ACTIVE, turn_index=1, round_number=3)
    before = scene.model_dump()
    assert start_round(scene) is False
    assert scene.model_dump() == before


def test_start_round_empty_raises_value_error() -> None:
    scene = scene_of(phase=COLLECTING)
    with pytest.raises(ValueError):
        start_round(scene)


# --------------------------------------------------------------------------- #
# pass_turn / back_turn
# --------------------------------------------------------------------------- #


def test_pass_turn_mid_round_advances_and_keeps_initiatives() -> None:
    scene = scene_of(p("A", 1, 15), p("B", 2, 9), p("C", 3))
    pass_turn(scene)
    assert (scene.turn_index, scene.round_number) == (1, 1)
    assert inits(scene) == [15, 9, None]


def test_pass_turn_at_round_end_increments_round_and_keeps_initiatives() -> None:
    scene = scene_of(p("A", 1, 15), p("B", 2, 9), p("C", 3, 2), turn_index=2)
    pass_turn(scene)
    assert (scene.turn_index, scene.round_number) == (0, 2)
    assert inits(scene) == [15, 9, 2]


def test_pass_turn_single_participant_closes_round_each_time() -> None:
    scene = scene_of(p("A", 1, 12))
    pass_turn(scene)
    assert scene.round_number == 2
    pass_turn(scene)
    assert scene.round_number == 3
    assert inits(scene) == [12]


def test_pass_turn_in_collecting_raises() -> None:
    scene = three(phase=COLLECTING)
    before = scene.model_dump()
    with pytest.raises(ValueError):
        pass_turn(scene)
    assert scene.model_dump() == before


def test_pass_turn_without_participants_raises() -> None:
    with pytest.raises(ValueError):
        pass_turn(scene_of())


def test_pass_turn_does_not_touch_other_fields() -> None:
    scene = three(turn_index=2)
    scene.participants[0].note = "Machucado"
    pass_turn(scene)
    assert scene.participants[0].note == "Machucado"
    assert names(scene.participants) == ["A", "B", "C"]
    assert scene.phase is ACTIVE


def test_back_turn_mid_round_keeps_initiatives() -> None:
    scene = scene_of(p("A", 1, 15), p("B", 2, 9), p("C", 3), turn_index=2)
    assert back_turn(scene) is True
    assert (scene.turn_index, scene.round_number) == (1, 1)
    assert inits(scene) == [15, 9, None]


def test_back_turn_first_of_round_one_returns_false_without_change() -> None:
    scene = scene_of(p("A", 1, 15), p("B", 2))
    before = scene.model_dump()
    assert back_turn(scene) is False
    assert scene.model_dump() == before


def test_back_turn_goes_down_a_round() -> None:
    scene = scene_of(p("A", 1, 15), p("B", 2, 4), turn_index=0, round_number=2)
    assert back_turn(scene) is True
    assert (scene.turn_index, scene.round_number) == (1, 1)
    assert inits(scene) == [15, 4]


def test_pass_then_back_round_trip_keeps_initiatives() -> None:
    scene = scene_of(p("A", 1, 15), p("B", 2, 9), p("C", 3, 1), turn_index=2)
    pass_turn(scene)
    assert scene.round_number == 2
    assert back_turn(scene) is True
    assert (scene.turn_index, scene.round_number) == (2, 1)
    assert inits(scene) == [15, 9, 1]


def test_back_turn_in_collecting_raises() -> None:
    with pytest.raises(ValueError):
        back_turn(three(phase=COLLECTING))


def test_back_turn_without_participants_raises() -> None:
    with pytest.raises(ValueError):
        back_turn(scene_of())


def test_back_turn_repeated_reaches_start_then_false() -> None:
    scene = three(turn_index=2)
    assert back_turn(scene) is True
    assert back_turn(scene) is True
    assert scene.turn_index == 0
    assert back_turn(scene) is False


# --------------------------------------------------------------------------- #
# current_participant / turn_roller_id
# --------------------------------------------------------------------------- #


def test_current_participant_returns_indexed() -> None:
    scene = three(turn_index=1)
    current = current_participant(scene)
    assert current is not None and current.name == "B"


def test_current_participant_is_none_while_collecting() -> None:
    assert current_participant(three(phase=COLLECTING)) is None
    assert current_participant(three(phase=COLLECTING, turn_index=1)) is None


def test_current_participant_empty_is_none() -> None:
    assert current_participant(scene_of()) is None


def test_current_participant_out_of_range_is_none() -> None:
    assert current_participant(three(turn_index=3)) is None
    assert current_participant(three(turn_index=40)) is None


def test_turn_roller_is_player_user_id() -> None:
    assert turn_roller_id(three(turn_index=1)) == 2


def test_turn_roller_for_npc_is_gm() -> None:
    scene = scene_of(p("A", 1), p("Goblin", None), turn_index=1)
    assert turn_roller_id(scene) == GM


def test_turn_roller_empty_is_none() -> None:
    assert turn_roller_id(scene_of()) is None


def test_turn_roller_out_of_range_is_none() -> None:
    assert turn_roller_id(three(turn_index=8)) is None


# --------------------------------------------------------------------------- #
# v4.2: fase REOPENED
# --------------------------------------------------------------------------- #


def test_reopen_collection_from_active_changes_only_the_phase() -> None:
    scene = scene_of(
        p("A", 1, 16, awaiting=1), p("B", 2, 15), p("C", 3, 9),
        phase=ACTIVE, turn_index=2, round_number=4,
    )
    before = scene.model_dump()
    assert reopen_collection(scene) is True
    assert scene.phase is REOPENED
    after = scene.model_dump()
    before["phase"] = after["phase"]
    assert after == before
    assert (scene.turn_index, scene.round_number) == (2, 4)


@pytest.mark.parametrize("phase", [COLLECTING, REOPENED])
def test_reopen_collection_in_other_phases_returns_false_and_changes_nothing(
    phase: ScenePhase,
) -> None:
    scene = three(phase=phase, turn_index=1, round_number=2)
    before = scene.model_dump()
    assert reopen_collection(scene) is False
    assert scene.model_dump() == before


def test_reopen_collection_twice_second_is_false() -> None:
    scene = three(phase=ACTIVE)
    assert reopen_collection(scene) is True
    assert reopen_collection(scene) is False
    assert scene.phase is REOPENED


def test_start_round_in_reopened_closes_without_reordering() -> None:
    # A ordem está de propósito fora da ordem de iniciativa (ajuste manual com /posicao).
    scene = scene_of(
        p("A", 1, 5), p("B", 2, 20), p("C", 3, None, awaiting=GM), p("D", 4, 12),
        phase=REOPENED, turn_index=2, round_number=3,
    )
    assert start_round(scene) is True
    assert scene.phase is ACTIVE
    assert names(scene.participants) == ["A", "B", "C", "D"]
    assert inits(scene) == [5, 20, None, 12]
    assert scene.round_number == 3
    assert scene.turn_index == 2
    assert scene.participants[2].awaiting_roll_from == GM


def test_start_round_reopened_empty_raises_value_error() -> None:
    with pytest.raises(ValueError):
        start_round(scene_of(phase=REOPENED))


def test_start_round_still_false_in_active_and_still_sorts_in_collecting() -> None:
    active = three(phase=ACTIVE, turn_index=1, round_number=2)
    before = active.model_dump()
    assert start_round(active) is False
    assert active.model_dump() == before
    collecting = scene_of(p("A", 1, 5), p("B", 2, 20), phase=COLLECTING, round_number=5)
    assert start_round(collecting) is True
    assert names(collecting.participants) == ["B", "A"]
    assert (collecting.round_number, collecting.turn_index) == (1, 0)


def reopened_scene(turn_index: int = 1) -> Scene:
    return scene_of(
        p("A", 1, 20, character_id=10), p("B", 2, 15, character_id=11), p("C", 3, 5),
        phase=REOPENED, turn_index=turn_index, round_number=2,
    )


def test_apply_roll_reopened_new_player_joins_below_the_current_turn() -> None:
    scene = reopened_scene(turn_index=1)  # B está na vez
    assert apply_roll(scene, 7, 10, [char(7, "Novo", 70)]) is RollEffect.JOINED
    assert names(scene.participants) == ["A", "B", "Novo", "C"]
    entry = scene.participants[2]
    assert (entry.user_id, entry.character_id, entry.initiative) == (7, 70, 10)
    assert scene.turn_index == 1
    assert current_participant(scene) is scene.participants[1]
    assert current_participant(scene).name == "B"  # type: ignore[union-attr]
    assert scene.phase is REOPENED
    assert scene.round_number == 2


def test_apply_roll_reopened_new_player_joins_above_the_current_turn() -> None:
    scene = reopened_scene(turn_index=1)  # B está na vez
    assert apply_roll(scene, 7, 30, [char(7, "Novo", 70)]) is RollEffect.JOINED
    assert names(scene.participants) == ["Novo", "A", "B", "C"]
    assert scene.turn_index == 2
    assert current_participant(scene).name == "B"  # type: ignore[union-attr]


def test_apply_roll_reopened_new_player_joins_at_the_end() -> None:
    scene = reopened_scene(turn_index=0)
    assert apply_roll(scene, 7, 1, [char(7, "Novo", 70)]) is RollEffect.JOINED
    assert names(scene.participants) == ["A", "B", "C", "Novo"]
    assert scene.turn_index == 0


def test_apply_roll_reopened_current_player_keeps_the_turn_when_entry_goes_above() -> None:
    scene = reopened_scene(turn_index=0)  # A (20) está na vez
    assert apply_roll(scene, 7, 25, [char(7, "Novo", 70)]) is RollEffect.JOINED
    assert names(scene.participants) == ["Novo", "A", "B", "C"]
    assert current_participant(scene).name == "A"  # type: ignore[union-attr]


def test_apply_roll_reopened_with_default_character_joins_with_it() -> None:
    scene = reopened_scene()
    mine = [char(7, "Um", 1), char(7, "Dois", 2, is_default=True)]
    assert apply_roll(scene, 7, 12, mine) is RollEffect.JOINED
    joined = [item for item in scene.participants if item.user_id == 7]
    assert len(joined) == 1
    assert (joined[0].name, joined[0].character_id) == ("Dois", 2)


def test_apply_roll_reopened_two_characters_without_default_asks_to_choose() -> None:
    scene = reopened_scene()
    before = scene.model_dump()
    mine = [char(7, "Um", 1), char(7, "Dois", 2)]
    assert apply_roll(scene, 7, 12, mine) is RollEffect.CHOOSE_CHARACTER
    assert scene.model_dump() == before


def test_apply_roll_reopened_player_already_in_order_is_none_and_initiative_stays() -> None:
    scene = reopened_scene()
    before = scene.model_dump()
    assert apply_roll(scene, 2, 99, [char(2, "B", 11)]) is RollEffect.NONE
    assert scene.model_dump() == before
    assert scene.participants[1].initiative == 15


def test_apply_roll_reopened_awaiting_reroll_is_rerolled() -> None:
    scene = scene_of(
        p("A", 1, 20), p("B", 2, 15, awaiting=2), phase=REOPENED, turn_index=0, round_number=2
    )
    assert apply_roll(scene, 2, 25, [char(2, "B")]) is RollEffect.REROLLED
    assert names(scene.participants) == ["B", "A"]
    assert scene.participants[0].initiative == 25
    assert scene.participants[0].awaiting_roll_from is None
    assert current_participant(scene).name == "A"  # type: ignore[union-attr]


def test_apply_roll_reopened_full_list() -> None:
    scene = scene_of(
        *[p(f"P{i}", 1000 + i, i) for i in range(MAX_PARTICIPANTS)], phase=REOPENED
    )
    before = scene.model_dump()
    assert apply_roll(scene, 7, 20, [char(7, "Z", 1)]) is RollEffect.FULL
    assert scene.model_dump() == before


def test_apply_roll_reopened_no_characters_is_no_character() -> None:
    scene = reopened_scene()
    before = scene.model_dump()
    assert apply_roll(scene, 7, 20, []) is RollEffect.NO_CHARACTER
    assert scene.model_dump() == before


def test_apply_roll_active_without_characters_is_still_none() -> None:
    scene = three(phase=ACTIVE)
    before = scene.model_dump()
    assert apply_roll(scene, 7, 20, []) is RollEffect.NONE
    assert scene.model_dump() == before


@pytest.mark.parametrize("phase", [COLLECTING, REOPENED])
def test_join_character_works_in_collecting_and_reopened(phase: ScenePhase) -> None:
    scene = scene_of(p("A", 1, 16), p("B", 2, 9), phase=phase)
    assert join_character(scene, char(3, "Noah", 33), 12) is True
    assert names(scene.participants) == ["A", "Noah", "B"]


def test_join_character_reopened_keeps_the_turn_on_the_same_person() -> None:
    scene = reopened_scene(turn_index=1)
    assert join_character(scene, char(7, "Novo", 70), 99) is True
    assert names(scene.participants) == ["Novo", "A", "B", "C"]
    assert current_participant(scene).name == "B"  # type: ignore[union-attr]


def test_join_character_reopened_false_when_owner_already_in_order() -> None:
    scene = reopened_scene()
    before = scene.model_dump()
    assert join_character(scene, char(2, "Outro", 99), 12) is False
    assert scene.model_dump() == before


def test_join_character_reopened_false_when_full() -> None:
    scene = scene_of(
        *[p(f"P{i}", 1000 + i, i) for i in range(MAX_PARTICIPANTS)], phase=REOPENED
    )
    before = scene.model_dump()
    assert join_character(scene, char(3, "Noah", 33), 12) is False
    assert scene.model_dump() == before


def test_pass_turn_in_reopened_raises_and_changes_nothing() -> None:
    scene = reopened_scene()
    before = scene.model_dump()
    with pytest.raises(ValueError):
        pass_turn(scene)
    assert scene.model_dump() == before


def test_back_turn_in_reopened_raises_and_changes_nothing() -> None:
    scene = reopened_scene()
    before = scene.model_dump()
    with pytest.raises(ValueError):
        back_turn(scene)
    assert scene.model_dump() == before


def test_current_participant_in_reopened_returns_who_is_on_turn() -> None:
    scene = reopened_scene(turn_index=2)
    current = current_participant(scene)
    assert current is not None and current.name == "C"
    assert turn_roller_id(scene) == 3


def test_current_participant_in_reopened_empty_or_out_of_range_is_none() -> None:
    assert current_participant(scene_of(phase=REOPENED)) is None
    assert current_participant(reopened_scene(turn_index=9)) is None


def test_set_initiative_in_reopened_follows_who_is_on_turn() -> None:
    scene = reopened_scene(turn_index=1)  # B na vez
    assert set_initiative(scene, 2, 30) == 0  # C vai para a frente
    assert names(scene.participants) == ["C", "A", "B"]
    assert current_participant(scene).name == "B"  # type: ignore[union-attr]


def test_add_npc_in_reopened_keeps_the_turn() -> None:
    scene = reopened_scene(turn_index=1)
    npc = add_npc(scene, "Goblin", 18)
    assert npc is not None
    assert names(scene.participants) == ["A", "Goblin", "B", "C"]
    assert current_participant(scene).name == "B"  # type: ignore[union-attr]


def test_request_reroll_works_in_reopened() -> None:
    scene = reopened_scene()
    result = request_reroll(scene, 2)
    assert result is not None and result.awaiting_roll_from == 2


# --------------------------------------------------------------------------- #
# v4.2: clear_initiative
# --------------------------------------------------------------------------- #


def test_clear_initiative_resets_initiative_and_awaiting_only() -> None:
    scene = scene_of(p("A", 1, 20), p("B", 2, 15, awaiting=2), p("C", 3, 5), turn_index=1)
    clear_initiative(scene, 1)
    assert inits(scene) == [20, None, 5]
    assert scene.participants[1].awaiting_roll_from is None
    assert names(scene.participants) == ["A", "B", "C"]
    assert scene.turn_index == 1


@pytest.mark.parametrize("phase", [COLLECTING, ACTIVE, REOPENED])
def test_clear_initiative_does_not_move_anyone_in_any_phase(phase: ScenePhase) -> None:
    scene = scene_of(p("A", 1, 20), p("B", 2, 15), p("C", 3, 5), phase=phase, turn_index=2)
    clear_initiative(scene, 0)
    assert names(scene.participants) == ["A", "B", "C"]
    assert inits(scene) == [None, 15, 5]
    assert scene.turn_index == 2
    assert scene.phase is phase


def test_clear_initiative_returns_none() -> None:
    scene = three()
    assert clear_initiative(scene, 0) is None


def test_clear_initiative_does_not_touch_other_participants() -> None:
    scene = scene_of(p("A", 1, 20, awaiting=1), p("B", 2, 15, awaiting=2))
    clear_initiative(scene, 1)
    assert scene.participants[0].initiative == 20
    assert scene.participants[0].awaiting_roll_from == 1


@pytest.mark.parametrize("index", [3, 10])
def test_clear_initiative_out_of_range_raises(index: int) -> None:
    scene = three()
    before = scene.model_dump()
    with pytest.raises(IndexError):
        clear_initiative(scene, index)
    assert scene.model_dump() == before
