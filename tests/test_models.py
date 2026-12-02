"""Testes dos modelos da v4 (contrato 3.1)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

import bot.domain.models as models
from bot.domain.models import (
    MAX_CHARACTERS_PER_USER,
    MAX_NAME_LENGTH,
    MAX_NOTE_LENGTH,
    MAX_PARTICIPANTS,
    MAX_POI_LENGTH,
    MAX_POINTS_OF_INTEREST,
    Character,
    GameTable,
    Participant,
    PointOfInterest,
    Scene,
    ScenePhase,
)


def test_constants() -> None:
    assert MAX_PARTICIPANTS == 25
    assert MAX_POINTS_OF_INTEREST == 25
    assert MAX_NAME_LENGTH == 80
    assert MAX_NOTE_LENGTH == 100
    assert MAX_POI_LENGTH == 100
    assert MAX_CHARACTERS_PER_USER == 10


def test_scene_mode_does_not_exist() -> None:
    assert not hasattr(models, "SceneMode")


def test_scene_phase_values() -> None:
    assert ScenePhase.COLLECTING == "collecting"
    assert ScenePhase.ACTIVE == "active"
    assert ScenePhase.REOPENED == "reopened"
    assert {member.value for member in ScenePhase} == {"collecting", "active", "reopened"}


def test_scene_phase_is_str_enum() -> None:
    assert isinstance(ScenePhase.COLLECTING, str)
    assert ScenePhase("active") is ScenePhase.ACTIVE
    assert ScenePhase("reopened") is ScenePhase.REOPENED


def test_game_table_fields_and_default_name() -> None:
    table = GameTable(channel_id=10, guild_id=1, gm_user_id=7)
    assert (table.channel_id, table.guild_id, table.gm_user_id) == (10, 1, 7)
    assert table.name == ""
    named = GameTable(channel_id=10, guild_id=1, gm_user_id=7, name="RPG TAL")
    assert named.name == "RPG TAL"
    assert set(GameTable.model_fields) == {"channel_id", "guild_id", "gm_user_id", "name"}


def test_game_table_is_mutable() -> None:
    table = GameTable(channel_id=10, guild_id=1, gm_user_id=7)
    table.gm_user_id = 8
    table.name = "Mesa"
    assert (table.gm_user_id, table.name) == (8, "Mesa")


def test_scene_phase_reopened_can_be_set() -> None:
    scene = Scene(guild_id=1, channel_id=2, gm_user_id=3, phase=ScenePhase.REOPENED)
    assert scene.phase is ScenePhase.REOPENED


def test_participant_defaults() -> None:
    p = Participant(name="Ethan")
    assert p.id is None
    assert p.user_id is None
    assert p.character_id is None
    assert p.note == ""
    assert p.initiative is None
    assert p.awaiting_roll_from is None


def test_participant_new_fields() -> None:
    p = Participant(name="Ethan", initiative=15, awaiting_roll_from=7)
    assert (p.initiative, p.awaiting_roll_from) == (15, 7)


def test_participant_has_no_roll_or_previous_roll() -> None:
    assert "roll" not in Participant.model_fields
    assert "previous_roll" not in Participant.model_fields
    p = Participant(name="A")
    assert not hasattr(p, "roll")
    assert not hasattr(p, "previous_roll")


def test_participant_fields_are_mutable() -> None:
    p = Participant(name="A")
    p.initiative = 12
    p.awaiting_roll_from = 3
    assert (p.initiative, p.awaiting_roll_from) == (12, 3)
    p.initiative = None
    p.awaiting_roll_from = None
    assert p.initiative is None
    assert p.awaiting_roll_from is None


def test_point_of_interest_has_no_resolved() -> None:
    assert "resolved" not in PointOfInterest.model_fields
    poi = PointOfInterest(text="Cama")
    assert poi.id is None
    assert poi.text == "Cama"
    assert not hasattr(poi, "resolved")


def test_scene_has_no_mode() -> None:
    assert "mode" not in Scene.model_fields
    scene = Scene(guild_id=1, channel_id=2, gm_user_id=3)
    assert not hasattr(scene, "mode")


def test_scene_defaults() -> None:
    scene = Scene(guild_id=1, channel_id=2, gm_user_id=3)
    assert scene.id is None
    assert scene.phase is ScenePhase.COLLECTING
    assert scene.round_number == 1
    assert scene.turn_index == 0
    assert scene.tracker_message_id is None
    assert scene.participants == []
    assert scene.points_of_interest == []


def test_scene_phase_can_be_set() -> None:
    scene = Scene(guild_id=1, channel_id=2, gm_user_id=3, phase=ScenePhase.ACTIVE)
    assert scene.phase is ScenePhase.ACTIVE
    scene.phase = ScenePhase.COLLECTING
    assert scene.phase is ScenePhase.COLLECTING


def test_scene_default_lists_are_not_shared() -> None:
    a = Scene(guild_id=1, channel_id=2, gm_user_id=3)
    b = Scene(guild_id=1, channel_id=3, gm_user_id=3)
    a.participants.append(Participant(name="X"))
    assert b.participants == []


def test_scene_is_mutable() -> None:
    scene = Scene(guild_id=1, channel_id=2, gm_user_id=3)
    scene.round_number = 5
    scene.turn_index = 2
    assert (scene.round_number, scene.turn_index) == (5, 2)


def test_character_has_no_color_or_avatar() -> None:
    assert "color" not in Character.model_fields
    assert "avatar_url" not in Character.model_fields
    character = Character(guild_id=1, owner_user_id=2, name="Aria")
    assert not hasattr(character, "color")
    assert not hasattr(character, "avatar_url")
    assert character.id is None


def test_character_is_default_is_false_by_default() -> None:
    assert "is_default" in Character.model_fields
    character = Character(guild_id=1, owner_user_id=2, name="Aria")
    assert character.is_default is False


def test_character_is_default_can_be_set() -> None:
    character = Character(guild_id=1, owner_user_id=2, name="Aria", is_default=True)
    assert character.is_default is True
    character.is_default = False
    assert character.is_default is False


def test_name_length_limits() -> None:
    assert Participant(name="a" * MAX_NAME_LENGTH).name == "a" * MAX_NAME_LENGTH
    assert Character(guild_id=1, owner_user_id=2, name="a" * MAX_NAME_LENGTH)
    with pytest.raises(ValidationError):
        Participant(name="")
    with pytest.raises(ValidationError):
        Participant(name="a" * (MAX_NAME_LENGTH + 1))
    with pytest.raises(ValidationError):
        Character(guild_id=1, owner_user_id=2, name="")
    with pytest.raises(ValidationError):
        Character(guild_id=1, owner_user_id=2, name="a" * (MAX_NAME_LENGTH + 1))


def test_note_and_poi_length_limits() -> None:
    assert Participant(name="A", note="n" * MAX_NOTE_LENGTH)
    with pytest.raises(ValidationError):
        Participant(name="A", note="n" * (MAX_NOTE_LENGTH + 1))
    assert PointOfInterest(text="p" * MAX_POI_LENGTH)
    with pytest.raises(ValidationError):
        PointOfInterest(text="")
    with pytest.raises(ValidationError):
        PointOfInterest(text="p" * (MAX_POI_LENGTH + 1))


def test_scene_round_and_turn_bounds() -> None:
    with pytest.raises(ValidationError):
        Scene(guild_id=1, channel_id=2, gm_user_id=3, round_number=0)
    with pytest.raises(ValidationError):
        Scene(guild_id=1, channel_id=2, gm_user_id=3, turn_index=-1)


def test_scene_list_caps() -> None:
    ok = Scene(
        guild_id=1,
        channel_id=2,
        gm_user_id=3,
        participants=[Participant(name=f"P{i}") for i in range(MAX_PARTICIPANTS)],
        points_of_interest=[PointOfInterest(text=f"x{i}") for i in range(MAX_POINTS_OF_INTEREST)],
    )
    assert len(ok.participants) == 25
    with pytest.raises(ValidationError):
        Scene(
            guild_id=1,
            channel_id=2,
            gm_user_id=3,
            participants=[Participant(name=f"P{i}") for i in range(MAX_PARTICIPANTS + 1)],
        )
    with pytest.raises(ValidationError):
        Scene(
            guild_id=1,
            channel_id=2,
            gm_user_id=3,
            points_of_interest=[
                PointOfInterest(text=f"x{i}") for i in range(MAX_POINTS_OF_INTEREST + 1)
            ],
        )
