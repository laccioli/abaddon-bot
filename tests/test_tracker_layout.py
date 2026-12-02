"""Testes do painel em texto puro, três cabeçalhos (contrato v4, seção 3.5)."""

from __future__ import annotations

import re

import pytest

from bot.domain.models import Participant, PointOfInterest, Scene, ScenePhase
from bot.domain.tracker_layout import (
    CLOSED_LABEL,
    COLLECTING_CALL,
    COLLECTING_LABEL,
    CONTENT_LIMIT,
    REOPENED_CALL,
    EMPTY_ORDER_LINE,
    IDLE_MARKER,
    LEGEND,
    MAX_NAME_DISPLAY,
    NAME_COLUMN,
    NEXT_LABEL,
    NO_ROLL,
    POI_HEADER,
    POI_WIDTH,
    ROLL_COLUMN,
    STATE_WIDTH,
    TITLE,
    TURN_MARKER,
    format_header,
    format_participant_row,
    format_roll,
    parse_points_of_interest,
    render_tracker,
    sanitize_text,
)

GM = 99
FENCE = "```text"
CLOSE = "```"
BAR_INDEX = 39
COLLECTING = ScenePhase.COLLECTING
ACTIVE = ScenePhase.ACTIVE
REOPENED = ScenePhase.REOPENED


def part(name: str = "X", **kwargs) -> Participant:  # type: ignore[no-untyped-def]
    return Participant(name=name, **kwargs)


def make_scene(participants: list[Participant] | None = None, pois: list[str] | None = None,
               phase: ScenePhase = ACTIVE, **kwargs) -> Scene:  # type: ignore[no-untyped-def]
    return Scene(
        guild_id=1,
        channel_id=2,
        gm_user_id=GM,
        phase=phase,
        participants=participants or [],
        points_of_interest=[PointOfInterest(text=t) for t in (pois or [])],
        **kwargs,
    )


def example_scene(pois: list[str] | None = None) -> Scene:
    """Rodada ativa do exemplo do contrato (Olivia na vez)."""
    return make_scene(
        [
            part("Olivia", user_id=111, initiative=16),
            part("Ethan", user_id=112, initiative=15, note="Machucado"),
            part("Stefhany", user_id=113, initiative=9),
            part("Noah", user_id=114, initiative=8, note="Desmaiado"),
            part("Shane", user_id=115, initiative=1),
        ],
        pois,
    )


# --------------------------------------------------------------------------- #
# Constantes
# --------------------------------------------------------------------------- #


def test_constants() -> None:
    assert CONTENT_LIMIT == 2000
    assert NAME_COLUMN == 27
    assert MAX_NAME_DISPLAY == 26
    assert ROLL_COLUMN == 9
    assert STATE_WIDTH == 24
    assert POI_WIDTH == 60
    assert TURN_MARKER == "-> "
    assert IDLE_MARKER == "   "
    assert NO_ROLL == "--"
    assert LEGEND == "_[] dados         //      () estado atual_"
    assert POI_HEADER == "### 🔍  PONTOS DE INTERESSE:"
    assert EMPTY_ORDER_LINE == "   Ninguém na ordem ainda."
    assert TITLE == "### ORDEM DE JOGADA"
    assert COLLECTING_LABEL == "AGUARDANDO INICIATIVA..."
    assert REOPENED_CALL == "➕ AGUARDANDO INICIATIVA..."
    assert COLLECTING_CALL == "👉 __ROLEM SEUS DADOS:__ @everyone"
    assert NEXT_LABEL == "👉 __PRÓXIMO A ROLAR:__"
    assert CLOSED_LABEL == "ENCERRADO ✅"


# --------------------------------------------------------------------------- #
# sanitize_text
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("simples", "simples"),
        ("com `crase`", "com 'crase'"),
        ("```bloco```", "'''bloco'''"),
        ("linha1\nlinha2", "linha1 linha2"),
        ("linha1\r\nlinha2", "linha1 linha2"),
        ("a\tb", "a b"),
        ("muitos     espacos", "muitos espacos"),
        ("  borda  ", "borda"),
        ("\n\n a \n\n b \n", "a b"),
        ("", ""),
        ("   \n\t ", ""),
        ("acentuação ção", "acentuação ção"),
    ],
)
def test_sanitize_text(raw: str, expected: str) -> None:
    assert sanitize_text(raw) == expected


# --------------------------------------------------------------------------- #
# format_roll
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, "--"), (0, "00"), (9, "09"), (15, "15"), (99, "99"), (105, "105"), (-3, "-3")],
)
def test_format_roll(value: int | None, expected: str) -> None:
    assert format_roll(value) == expected


# --------------------------------------------------------------------------- #
# format_participant_row
# --------------------------------------------------------------------------- #


def test_row_example_active_with_state() -> None:
    row = format_participant_row(part("Ethan", initiative=15, note="Machucado"), active=True)
    assert row == "-> Ethan                      [15]     |   (MACHUCADO)"


def test_row_example_idle_without_state() -> None:
    row = format_participant_row(part("Olivia", initiative=16), active=False)
    assert row == "   Olivia                     [16]     |"


def test_row_example_single_digit_is_zero_padded() -> None:
    row = format_participant_row(part("Stefhany", initiative=9), active=False)
    assert row == "   Stefhany                   [09]     |"


def test_row_example_npc_waiting_for_gm_roll() -> None:
    row = format_participant_row(part("Goblin"), active=False)
    assert row == "   Goblin                     [--]     |"


def test_row_uses_initiative_not_roll() -> None:
    row = format_participant_row(part("Ana", initiative=7, awaiting_roll_from=1), active=False)
    assert row == "   Ana                        [07]     |"


def test_row_without_state_ends_at_bar() -> None:
    row = format_participant_row(part("Shane", note=""), active=True)
    assert row.endswith("|")
    assert not row.endswith(" ")


def test_row_whitespace_only_note_counts_as_empty() -> None:
    row = format_participant_row(part("Shane", note="  \n\t "), active=False)
    assert row.endswith("|")


@pytest.mark.parametrize("active", [True, False])
def test_row_marker(active: bool) -> None:
    row = format_participant_row(part("Ana"), active=active)
    assert row.startswith(TURN_MARKER if active else IDLE_MARKER)
    assert row[3:6] == "Ana"


@pytest.mark.parametrize("initiative", [None, 0, 7, 15, 99, 105, -3, 1234567])
@pytest.mark.parametrize("name", ["Al", "Ethan", "N" * 26, "N" * 27, "N" * 80])
def test_row_bar_at_column_39(initiative: int | None, name: str) -> None:
    row = format_participant_row(part(name, initiative=initiative, note="ok"), active=False)
    if initiative is None or len(format_roll(initiative)) <= 7:
        assert row.index("|") == BAR_INDEX
    assert row.count("|") == 1


def test_row_name_exactly_max_is_not_cut() -> None:
    name = "N" * 26
    row = format_participant_row(part(name), active=False)
    assert row[3:29] == name
    assert "…" not in row


def test_row_long_name_is_cut_to_25_plus_ellipsis() -> None:
    row = format_participant_row(part("N" * 80), active=False)
    assert row[3:29] == "N" * 25 + "…"
    assert row[3:30] == ("N" * 25 + "…").ljust(27)


def test_row_name_is_sanitized() -> None:
    row = format_participant_row(part("Al`ex\nia"), active=False)
    assert "`" not in row
    assert "\n" not in row
    assert row[3:12] == "Al'ex ia "


def test_row_roll_brackets_padded_to_nine() -> None:
    row = format_participant_row(part("Ana", initiative=15), active=False)
    assert row[30:39] == "[15]     "


def test_row_state_uppercase() -> None:
    row = format_participant_row(part("Ana", note="machucado"), active=False)
    assert row.endswith("|   (MACHUCADO)")


def test_row_state_uppercase_accents() -> None:
    row = format_participant_row(part("Ana", note="pés quebrados"), active=False)
    assert row.endswith("|   (PÉS QUEBRADOS)")


def test_row_state_is_sanitized() -> None:
    row = format_participant_row(part("Ana", note="a`b\nc"), active=False)
    assert "`" not in row
    assert row.endswith("|   (A'B C)")


def test_row_state_exactly_24_not_cut() -> None:
    row = format_participant_row(part("Ana", note="a" * 24), active=False)
    assert row.endswith("|   (" + "A" * 24 + ")")


def test_row_state_over_24_is_cut_to_23_plus_ellipsis() -> None:
    row = format_participant_row(part("Ana", note="a" * 100), active=False)
    assert row.endswith("|   (" + "A" * 23 + "…)")


def test_row_max_length() -> None:
    row = format_participant_row(part("N" * 80, initiative=1234567, note="z" * 100), active=True)
    assert "\n" not in row
    assert len(row) <= 3 + 27 + 9 + 1 + 3 + 1 + 24 + 1


# --------------------------------------------------------------------------- #
# format_header: os três cabeçalhos
# --------------------------------------------------------------------------- #


def test_header_collecting_exact() -> None:
    scene = make_scene([part("Olivia", user_id=1, initiative=16)], phase=COLLECTING)
    assert format_header(scene) == (
        "### ORDEM DE JOGADA  |   AGUARDANDO INICIATIVA...  |  👉 __ROLEM SEUS DADOS:__ @everyone"
    )


def test_header_collecting_empty_scene_is_the_same() -> None:
    assert format_header(make_scene([], phase=COLLECTING)) == (
        "### ORDEM DE JOGADA  |   AGUARDANDO INICIATIVA...  |  👉 __ROLEM SEUS DADOS:__ @everyone"
    )


def test_header_active_round_one_player_on_turn_exact() -> None:
    scene = make_scene([part("Ethan", user_id=111)])
    assert format_header(scene) == (
        "### ORDEM DE JOGADA  |   RODADA #01  |  👉 __PRÓXIMO A ROLAR:__ <@111>"
    )


def test_header_closed_round_four_exact() -> None:
    scene = make_scene([part("A", user_id=1)], round_number=4)
    assert format_header(scene, closed=True) == "### ORDEM DE JOGADA  |   RODADA #04  |  ENCERRADO ✅"


def test_header_closed_while_still_collecting_exact() -> None:
    scene = make_scene([part("A", user_id=1)], phase=COLLECTING)
    assert format_header(scene, closed=True) == (
        "### ORDEM DE JOGADA  |   AGUARDANDO INICIATIVA...  |  ENCERRADO ✅"
    )


def test_header_reopened_round_two_exact() -> None:
    scene = make_scene(
        [part("Olivia", user_id=111, initiative=16)], phase=REOPENED, round_number=2
    )
    assert format_header(scene) == (
        "### ORDEM DE JOGADA  |   RODADA #02  |  ➕ AGUARDANDO INICIATIVA..."
    )


def test_header_reopened_ignores_who_is_on_turn() -> None:
    scene = make_scene(
        [part("A", user_id=1), part("Goblin")], phase=REOPENED, turn_index=1
    )
    text = format_header(scene)
    assert text.endswith(REOPENED_CALL)
    assert "<@" not in text


def test_header_reopened_closed_exact() -> None:
    scene = make_scene([part("A", user_id=1)], phase=REOPENED, round_number=4)
    assert format_header(scene, closed=True) == (
        "### ORDEM DE JOGADA  |   RODADA #04  |  ENCERRADO ✅"
    )


def test_header_closed_has_no_mention_even_for_npc_on_turn() -> None:
    scene = make_scene([part("Goblin")])
    text = format_header(scene, closed=True)
    assert "<@" not in text
    assert "`" not in text
    assert text.endswith("ENCERRADO ✅")


def test_header_follows_turn_index() -> None:
    scene = make_scene([part("A", user_id=1), part("B", user_id=2)], turn_index=1)
    assert format_header(scene).endswith("__PRÓXIMO A ROLAR:__ <@2>")


def test_header_collecting_ignores_turn_index() -> None:
    scene = make_scene([part("A", user_id=1), part("B", user_id=2)], phase=COLLECTING,
                       turn_index=1)
    assert "<@" not in format_header(scene)


def test_header_round_number() -> None:
    scene = make_scene([part("A", user_id=1)], round_number=12)
    assert "RODADA #12" in format_header(scene)
    scene = make_scene([part("A", user_id=1)], round_number=100)
    assert "RODADA #100" in format_header(scene)


def test_header_npc_points_to_gm() -> None:
    scene = make_scene([part("Goblin")])
    assert format_header(scene) == (
        f"### ORDEM DE JOGADA  |   RODADA #01  |  👉 __PRÓXIMO A ROLAR:__ `Goblin` (<@{GM}>)"
    )


def test_header_npc_name_is_sanitized_and_cut() -> None:
    scene = make_scene([part("Go`b\nlin")])
    assert format_header(scene).endswith(f"`Go'b lin` (<@{GM}>)")
    scene = make_scene([part("G" * 80)])
    assert format_header(scene).endswith(f"`{'G' * 25}…` (<@{GM}>)")


def test_header_active_empty_scene() -> None:
    scene = make_scene([])
    assert format_header(scene) == "### ORDEM DE JOGADA  |   RODADA #01  |  👉 __PRÓXIMO A ROLAR:__ —"


def test_header_turn_index_out_of_range() -> None:
    scene = make_scene([part("A", user_id=1)], turn_index=5)
    assert format_header(scene).endswith("__PRÓXIMO A ROLAR:__ —")


# --------------------------------------------------------------------------- #
# parse_points_of_interest
# --------------------------------------------------------------------------- #


def test_parse_pois_commas() -> None:
    assert parse_points_of_interest("Cama, Armário") == ["Cama", "Armário"]


def test_parse_pois_newlines() -> None:
    assert parse_points_of_interest("Cama\nArmário\r\nJanela") == ["Cama", "Armário", "Janela"]


def test_parse_pois_mixed_separators() -> None:
    assert parse_points_of_interest("a, b\nc,d") == ["a", "b", "c", "d"]


@pytest.mark.parametrize("text", ["", " , ,\n", "   ", ",,,", "\n\n"])
def test_parse_pois_empty_inputs(text: str) -> None:
    assert parse_points_of_interest(text) == []


def test_parse_pois_discards_empty_items_between() -> None:
    assert parse_points_of_interest("a,,\n\n b ,") == ["a", "b"]


def test_parse_pois_sanitizes_each_item() -> None:
    assert parse_points_of_interest("  uma   `porta`  ,\t dois\tmundos ") == [
        "uma 'porta'",
        "dois mundos",
    ]


def test_parse_pois_cuts_each_item_to_100() -> None:
    result = parse_points_of_interest("x" * 150 + ", curto")
    assert result == ["x" * 100, "curto"]


def test_parse_pois_keeps_exactly_100() -> None:
    assert parse_points_of_interest("y" * 100) == ["y" * 100]


def test_parse_pois_limits_to_25_in_order() -> None:
    text = ", ".join(f"p{i}" for i in range(40))
    result = parse_points_of_interest(text)
    assert result == [f"p{i}" for i in range(25)]


def test_parse_pois_limit_counts_only_non_empty_items() -> None:
    text = ",,".join(f"p{i}" for i in range(30))
    assert parse_points_of_interest(text) == [f"p{i}" for i in range(25)]


# --------------------------------------------------------------------------- #
# render_tracker: formatos-alvo
# --------------------------------------------------------------------------- #

ACTIVE_TARGET = "\n".join(
    [
        "### ORDEM DE JOGADA  |   RODADA #01  |  👉 __PRÓXIMO A ROLAR:__ <@111>",
        "```text",
        "-> Olivia                     [16]     |",
        "   Ethan                      [15]     |   (MACHUCADO)",
        "   Stefhany                   [09]     |",
        "   Noah                       [08]     |   (DESMAIADO)",
        "   Shane                      [01]     |",
        "```",
        "_[] dados         //      () estado atual_",
        "### 🔍  PONTOS DE INTERESSE:",
        "```text",
        "-  Cama",
        "-  Armário",
        "```",
    ]
)

COLLECTING_TARGET = "\n".join(
    [
        "### ORDEM DE JOGADA  |   AGUARDANDO INICIATIVA...  |  👉 __ROLEM SEUS DADOS:__ @everyone",
        "```text",
        "   Olivia                     [16]     |",
        "   Ethan                      [15]     |",
        "```",
        "_[] dados         //      () estado atual_",
    ]
)


def collecting_scene() -> Scene:
    return make_scene(
        [part("Olivia", user_id=111, initiative=16), part("Ethan", user_id=112, initiative=15)],
        phase=COLLECTING,
    )


def test_render_active_matches_contract_target_exactly() -> None:
    assert render_tracker(example_scene(["Cama", "Armário"])) == ACTIVE_TARGET


def test_render_collecting_matches_contract_target_exactly() -> None:
    assert render_tracker(collecting_scene()) == COLLECTING_TARGET


def test_render_closed_matches_expected_exactly() -> None:
    scene = example_scene(["Cama", "Armário"])
    scene.round_number = 4
    expected = "\n".join(
        [
            "### ORDEM DE JOGADA  |   RODADA #04  |  ENCERRADO ✅",
            "```text",
            "   Olivia                     [16]     |",
            "   Ethan                      [15]     |   (MACHUCADO)",
            "   Stefhany                   [09]     |",
            "   Noah                       [08]     |   (DESMAIADO)",
            "   Shane                      [01]     |",
            "```",
            "_[] dados         //      () estado atual_",
            "### 🔍  PONTOS DE INTERESSE:",
            "```text",
            "-  Cama",
            "-  Armário",
            "```",
        ]
    )
    assert render_tracker(scene, closed=True) == expected


def test_render_closed_has_no_turn_marker_line() -> None:
    for turn_index in range(5):
        scene = example_scene(["Cama"])
        scene.turn_index = turn_index
        lines = render_tracker(scene, closed=True).split("\n")
        assert not any(line.startswith("->") for line in lines)
        assert not any(line.startswith(TURN_MARKER) for line in lines)


def test_render_closed_keeps_points_of_interest() -> None:
    text = render_tracker(example_scene(["Cama", "Armário"]), closed=True)
    assert text.split("\n")[-5:] == [POI_HEADER, FENCE, "-  Cama", "-  Armário", CLOSE]


def test_render_closed_without_pois_ends_at_legend() -> None:
    text = render_tracker(example_scene(), closed=True)
    assert text.endswith(LEGEND)
    assert POI_HEADER not in text


def test_render_closed_header_is_format_header_closed() -> None:
    scene = example_scene()
    assert render_tracker(scene, closed=True).split("\n")[0] == format_header(scene, closed=True)


def test_render_closed_from_collecting_phase() -> None:
    text = render_tracker(collecting_scene(), closed=True)
    lines = text.split("\n")
    assert lines[0] == "### ORDEM DE JOGADA  |   AGUARDANDO INICIATIVA...  |  ENCERRADO ✅"
    assert not any(line.startswith("->") for line in lines)


def reopened_scene(turn_index: int = 0) -> Scene:
    return make_scene(
        [
            part("Olivia", user_id=111, initiative=16),
            part("Ethan", user_id=112, initiative=15, note="Machucado"),
            part("Stefhany", user_id=113, initiative=9),
        ],
        phase=REOPENED,
        round_number=2,
        turn_index=turn_index,
    )


def test_render_reopened_matches_expected_exactly() -> None:
    expected = "\n".join(
        [
            "### ORDEM DE JOGADA  |   RODADA #02  |  ➕ AGUARDANDO INICIATIVA...",
            "```text",
            "   Olivia                     [16]     |",
            "-> Ethan                      [15]     |   (MACHUCADO)",
            "   Stefhany                   [09]     |",
            "```",
            "_[] dados         //      () estado atual_",
        ]
    )
    assert render_tracker(reopened_scene(turn_index=1)) == expected


@pytest.mark.parametrize("turn_index", [0, 1, 2])
def test_render_reopened_keeps_the_arrow_on_whoever_is_on_turn(turn_index: int) -> None:
    lines = render_tracker(reopened_scene(turn_index)).split("\n")
    arrows = [line for line in lines if line.startswith(TURN_MARKER)]
    assert len(arrows) == 1
    assert lines[2 + turn_index].startswith(TURN_MARKER)


def test_render_reopened_with_pois_keeps_the_section() -> None:
    scene = reopened_scene()
    scene.points_of_interest = [PointOfInterest(text="Cama")]
    text = render_tracker(scene)
    assert text.split("\n")[-4:] == [POI_HEADER, FENCE, "-  Cama", CLOSE]


def test_render_reopened_closed_has_no_arrow_and_says_closed() -> None:
    scene = reopened_scene(turn_index=1)
    scene.points_of_interest = [PointOfInterest(text="Cama")]
    lines = render_tracker(scene, closed=True).split("\n")
    assert lines[0] == "### ORDEM DE JOGADA  |   RODADA #02  |  ENCERRADO ✅"
    assert not any(line.startswith("->") for line in lines)
    assert lines[-4:] == [POI_HEADER, FENCE, "-  Cama", CLOSE]


def test_render_reopened_empty_order() -> None:
    scene = make_scene([], phase=REOPENED)
    assert render_tracker(scene).split("\n")[2] == EMPTY_ORDER_LINE


def test_render_collecting_never_has_turn_marker() -> None:
    for turn_index in range(2):
        scene = collecting_scene()
        scene.turn_index = turn_index
        lines = render_tracker(scene).split("\n")
        assert not any(line.startswith("->") for line in lines)


def test_render_collecting_without_pois_has_no_poi_section() -> None:
    assert POI_HEADER not in render_tracker(collecting_scene())


def test_render_collecting_keeps_points_of_interest() -> None:
    scene = collecting_scene()
    scene.points_of_interest = [PointOfInterest(text="Cama")]
    text = render_tracker(scene)
    assert text.split("\n")[-4:] == [POI_HEADER, FENCE, "-  Cama", CLOSE]


def test_render_collecting_npc_without_initiative_shows_dashes() -> None:
    scene = make_scene([part("Goblin", awaiting_roll_from=GM)], phase=COLLECTING)
    assert render_tracker(scene).split("\n")[2] == "   Goblin                     [--]     |"


def test_render_has_no_trailing_newline_or_blank_lines() -> None:
    for text in (
        render_tracker(example_scene(["Cama", "Armário"])),
        render_tracker(collecting_scene()),
        render_tracker(example_scene(["Cama"]), closed=True),
    ):
        assert not text.endswith("\n")
        assert "" not in text.split("\n")


def test_render_without_pois_ends_at_legend() -> None:
    text = render_tracker(example_scene())
    expected = "\n".join(ACTIVE_TARGET.split("\n")[:9])
    assert text == expected
    assert text.endswith(LEGEND)
    assert POI_HEADER not in text


def test_render_empty_order_active() -> None:
    text = render_tracker(make_scene([]))
    assert text == "\n".join(
        [
            "### ORDEM DE JOGADA  |   RODADA #01  |  👉 __PRÓXIMO A ROLAR:__ —",
            "```text",
            "   Ninguém na ordem ainda.",
            "```",
            LEGEND,
        ]
    )


def test_render_empty_order_collecting() -> None:
    text = render_tracker(make_scene([], phase=COLLECTING))
    assert text == "\n".join(
        [
            "### ORDEM DE JOGADA  |   AGUARDANDO INICIATIVA...  |  👉 __ROLEM SEUS DADOS:__ @everyone",
            "```text",
            "   Ninguém na ordem ainda.",
            "```",
            LEGEND,
        ]
    )


def test_render_empty_order_with_pois() -> None:
    text = render_tracker(make_scene([], ["Cama"]))
    lines = text.split("\n")
    assert lines[2] == EMPTY_ORDER_LINE
    assert lines[-4:] == [POI_HEADER, FENCE, "-  Cama", CLOSE]


def test_render_marker_only_on_turn_index() -> None:
    scene = make_scene([part("A", user_id=1), part("B", user_id=2), part("C", user_id=3)],
                       turn_index=1)
    rows = render_tracker(scene).split("\n")[2:5]
    assert [r.startswith(TURN_MARKER) for r in rows] == [False, True, False]
    assert [r.startswith(IDLE_MARKER) for r in rows] == [True, False, True]


def test_render_rows_equal_format_participant_row() -> None:
    scene = example_scene()
    lines = render_tracker(scene).split("\n")
    for index, participant in enumerate(scene.participants):
        assert lines[2 + index] == format_participant_row(
            participant, active=index == scene.turn_index
        )


def test_render_uses_header_and_legend() -> None:
    scene = example_scene(["Cama"])
    lines = render_tracker(scene).split("\n")
    assert lines[0] == format_header(scene)
    assert LEGEND in lines


def test_render_round_in_header() -> None:
    scene = example_scene()
    scene.round_number = 7
    assert render_tracker(scene).split("\n")[0].count("RODADA #07") == 1


def test_render_no_ansi_codes() -> None:
    scene = example_scene(["Cama", "Armário"])
    scene.participants[0].note = "Sangrando"
    text = render_tracker(scene)
    assert "\x1b" not in text
    assert "```ansi" not in text


def test_render_backticks_in_names_notes_and_pois_are_neutralized() -> None:
    scene = make_scene(
        [part("Al`ex", user_id=1, note="`estado`"), part("```Bad```", user_id=2)],
        ["porta `fechada`", "```"],
    )
    text = render_tracker(scene)
    # só as 4 cercas (abre/fecha) dos dois blocos: 12 crases
    assert text.count("`") == 12
    assert "Al'ex" in text
    assert "'ESTADO'" in text
    assert "porta 'fechada'" in text


def test_render_npc_turn_backticks_only_around_name_in_header() -> None:
    scene = make_scene([part("Go`blin")])
    text = render_tracker(scene)
    assert text.count("`") == 6 + 2
    assert text.count("`") % 2 == 0


def test_render_closed_npc_turn_has_no_header_backticks() -> None:
    scene = make_scene([part("Goblin")])
    assert render_tracker(scene, closed=True).count("`") == 6


def test_render_poi_lines_are_sanitized_and_prefixed() -> None:
    text = render_tracker(make_scene([part("A", user_id=1)], ["linha1\nlinha2"]))
    assert "-  linha1 linha2" in text.split("\n")


# --------------------------------------------------------------------------- #
# render_tracker: garantia de tamanho (fase de coleta, rodada ativa e encerrado)
# --------------------------------------------------------------------------- #


def max_scene(
    pois: int = 25, turn_index: int = 0, npc: bool = False, phase: ScenePhase = ACTIVE
) -> Scene:
    participants = [
        part(
            f"{i:02d}" + "N" * 78,
            user_id=None if npc else 1000 + i,
            initiative=i,
            note=f"{i:02d}" + "e" * 98,
        )
        for i in range(25)
    ]
    return make_scene(
        participants,
        [f"{i:02d}" + "p" * 98 for i in range(pois)],
        phase=phase,
        turn_index=turn_index,
    )


FORMS = [
    pytest.param(COLLECTING, False, id="coleta"),
    pytest.param(ACTIVE, False, id="rodada"),
    pytest.param(ACTIVE, True, id="encerrado"),
    pytest.param(REOPENED, False, id="reaberta"),
    pytest.param(REOPENED, True, id="reaberta-encerrada"),
]


def shows_marker(phase: ScenePhase, closed: bool) -> bool:
    return phase in (ACTIVE, REOPENED) and not closed


@pytest.mark.parametrize(("phase", "closed"), FORMS)
@pytest.mark.parametrize("pois", [0, 1, 5, 25])
@pytest.mark.parametrize("turn_index", [0, 12, 24])
@pytest.mark.parametrize("npc", [False, True])
def test_render_max_scene_fits_and_keeps_all_participants(
    phase: ScenePhase, closed: bool, pois: int, turn_index: int, npc: bool
) -> None:
    scene = max_scene(pois, turn_index, npc, phase)
    text = render_tracker(scene, closed=closed)
    assert len(text) <= CONTENT_LIMIT
    assert text.count("`") % 2 == 0
    lines = text.split("\n")
    show_marker = shows_marker(phase, closed)
    for index, participant in enumerate(scene.participants):
        assert format_participant_row(participant, active=show_marker and index == turn_index) in lines
    assert lines[0] == format_header(scene, closed=closed)
    assert LEGEND in lines
    if not show_marker:
        assert not any(line.startswith("->") for line in lines)


@pytest.mark.parametrize(("phase", "closed"), FORMS)
def test_render_max_scene_blocks_are_balanced(phase: ScenePhase, closed: bool) -> None:
    text = render_tracker(max_scene(phase=phase), closed=closed)
    lines = text.split("\n")
    fences_open = [i for i, line in enumerate(lines) if line == FENCE]
    fences_close = [i for i, line in enumerate(lines) if line == CLOSE]
    assert len(fences_open) == len(fences_close)
    assert all(o < c for o, c in zip(fences_open, fences_close, strict=True))


@pytest.mark.parametrize(("phase", "closed"), FORMS)
def test_render_without_pois_in_max_scene_has_no_poi_section(
    phase: ScenePhase, closed: bool
) -> None:
    text = render_tracker(max_scene(pois=0, phase=phase), closed=closed)
    assert POI_HEADER not in text
    assert text.endswith(LEGEND)


def _poi_lines(text: str) -> list[str]:
    lines = text.split("\n")
    start = lines.index(POI_HEADER)
    assert lines[start + 1] == FENCE
    end = lines.index(CLOSE, start + 2)
    return lines[start + 2 : end]


def _scene_that_needs_degradation(phase: ScenePhase = ACTIVE) -> tuple[Scene, int]:
    """Cena em que os pontos de 100 caracteres não cabem inteiros, mas cortados em 60 cabem."""
    base = 20
    participants = [
        part(f"P{i:02d}", user_id=2000 + i, initiative=i, note="e" * 100) for i in range(base)
    ]
    base_len = len(render_tracker(make_scene(participants, phase=phase)))
    overhead = (1 + len(POI_HEADER)) + (1 + len(FENCE)) + (1 + len(CLOSE))
    for n in range(1, 26):
        full = base_len + overhead + n * (1 + 3 + 100)
        reduced = base_len + overhead + n * (1 + 3 + POI_WIDTH)
        if full > CONTENT_LIMIT:
            assert reduced <= CONTENT_LIMIT, "cenário de teste mal calibrado"
            return make_scene(participants, ["q" * 100] * n, phase=phase), n
    raise AssertionError("cenário de teste mal calibrado")


@pytest.mark.parametrize(("phase", "closed"), FORMS)
def test_render_degrades_pois_by_cutting_each_to_poi_width(
    phase: ScenePhase, closed: bool
) -> None:
    scene, n = _scene_that_needs_degradation(phase)
    text = render_tracker(scene, closed=closed)
    assert len(text) <= CONTENT_LIMIT
    pois = _poi_lines(text)
    assert len(pois) == n
    assert pois == ["-  " + "q" * 59 + "…"] * n
    # as linhas de participante continuam inteiras
    lines = text.split("\n")
    show_marker = shows_marker(phase, closed)
    for index, participant in enumerate(scene.participants):
        assert format_participant_row(participant, active=show_marker and index == 0) in lines


@pytest.mark.parametrize(("phase", "closed"), FORMS)
def test_render_degrades_by_dropping_trailing_pois_with_summary(
    phase: ScenePhase, closed: bool
) -> None:
    text = render_tracker(max_scene(pois=25, turn_index=0, phase=phase), closed=closed)
    assert len(text) <= CONTENT_LIMIT
    if POI_HEADER not in text:
        # degradação 3: a seção inteira some, o texto termina na legenda
        assert text.endswith(LEGEND)
        assert text.count("`") % 2 == 0
        pytest.skip("cena máxima não deixa espaço nem para um ponto (degradação 3)")
    block = _poi_lines(text)
    assert block, "bloco de pontos vazio"
    summary = re.fullmatch(r"…  e mais (\d+)", block[-1])
    assert summary is not None
    kept = block[:-1]
    assert 1 <= len(kept) <= 24
    assert len(kept) + int(summary.group(1)) == 25
    assert all(line.startswith("-  ") for line in kept)
    # os mantidos são os primeiros, na ordem
    assert [line[3:6] for line in kept] == [f"{i:02d}" + "p" for i in range(len(kept))]


def test_render_many_short_pois_unaffected_when_they_fit() -> None:
    scene = make_scene([part("A", user_id=1)], [f"poi{i}" for i in range(25)])
    text = render_tracker(scene)
    assert _poi_lines(text) == [f"-  poi{i}" for i in range(25)]
