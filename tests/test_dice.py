"""Testes do motor de dados estilo Rollem (contrato v4, seções 3.2 e 3.2.6).

O gerador é um objeto falso roteirizado: só tem `randint(a, b)`, devolve valores de uma lista na
ordem e registra as chamadas. Assim os testes verificam o contrato sem depender do código.
"""

from __future__ import annotations

import math
import random
from collections import Counter

import pytest

from bot.domain.dice import (
    ARROW,
    MAX_COMMENT_LENGTH,
    MAX_DEPTH,
    MAX_DICE,
    MAX_EXPLOSIONS,
    MAX_NUMBER,
    MAX_REPEAT,
    MAX_REROLLS,
    MAX_SIDES,
    MAX_TOTAL_DICE,
    MESSAGE_LIMIT,
    MIN_SIDES,
    DiceParseError,
    DiceTermResult,
    DieResult,
    RollLine,
    RollOutcome,
    capture_value,
    format_line,
    format_number,
    format_outcome,
    parse_roll,
    roll,
)


class ScriptedRng:
    """Gerador falso: `randint` devolve os valores roteirizados, na ordem, e registra as chamadas."""

    def __init__(self, values: list[int], default: int | None = None) -> None:
        self.values = list(values)
        self.default = default
        self.calls: list[tuple[int, int]] = []
        self._next = 0

    def randint(self, a: int, b: int) -> int:
        self.calls.append((a, b))
        if self._next < len(self.values):
            value = self.values[self._next]
            self._next += 1
        elif self.default is not None:
            value = self.default
        else:
            raise AssertionError(f"randint({a}, {b}) chamado além dos valores roteirizados")
        assert a <= value <= b, f"roteiro inválido: {value} fora de [{a}, {b}]"
        return value

    @property
    def consumed_all(self) -> bool:
        return self._next == len(self.values)


def run(text: str, values: list[int], *, require_dice: bool = True,
        default: int | None = None) -> tuple[RollOutcome, ScriptedRng]:
    request = parse_roll(text, require_dice=require_dice)
    assert request is not None, f"{text!r} deveria ser rolagem"
    rng = ScriptedRng(values, default)
    outcome = roll(request, rng)  # type: ignore[arg-type]
    return outcome, rng


def text_of(text: str, values: list[int]) -> str:
    outcome, rng = run(text, values)
    assert rng.consumed_all, "nem todos os valores roteirizados foram usados"
    return format_outcome(outcome)


def dice_values(term: DiceTermResult) -> list[int]:
    return [d.value for d in term.dice]


def kept_flags(term: DiceTermResult) -> list[bool]:
    return [d.kept for d in term.dice]


def bold_flags(term: DiceTermResult) -> list[bool]:
    return [d.highlighted for d in term.dice]


def make_line(**kwargs) -> RollLine:  # type: ignore[no-untyped-def]
    data = {"total": 1, "expression": "1d20", "breakdown": "[1] 1d20", "terms": ()}
    data.update(kwargs)
    return RollLine(**data)


# --------------------------------------------------------------------------- #
# Constantes
# --------------------------------------------------------------------------- #


def test_constants() -> None:
    assert MAX_DICE == 100
    assert MIN_SIDES == 2
    assert MAX_SIDES == 1000
    assert MAX_REPEAT == 20
    assert MAX_TOTAL_DICE == 500
    assert MAX_NUMBER == 1_000_000
    assert MAX_DEPTH == 20
    assert MAX_EXPLOSIONS == 100
    assert MAX_REROLLS == 100
    assert MAX_COMMENT_LENGTH == 100
    assert MESSAGE_LIMIT == 2000
    assert ARROW == "⟵"


# --------------------------------------------------------------------------- #
# parse_roll: tabela 3.2.2
# --------------------------------------------------------------------------- #

ROLLS = [
    "1d20", "d20", "D20", "  2d6+3  ", "2d6 + 3", "2#d20", "4d6kh3", "2d20kl1", "4d6d1",
    "1d6!", "2d6!3", "2d6r1", "2d6ro<3", "3d10>=7", "10d6>>4", "(2d6+4)*2", "-1d6+10", "d%",
    "4dF", "3d6ns", "10d3!k5",
]

NOT_ROLLS = [
    "", "   ", "oi", "rolo 1d20", "2+2", "10", "1d", "d", "1d20+", "1d20abc", "1d20kh",
    "1.5d6", "3# oi", "&", "& oi", "(1d6",
]

PARSE_ERRORS = [
    "0d6", "101d6", "d1", "d0", "1d1001", "999d99999", "21#d20", "0#d20", "20#100d6",
    "6#100d6", "4d6kh3kl1", "4d6kh3dl1", "4d6nsns", "2d6r1r2", "1d6!1", "1d6!7", "1d6r<=6",
    "1d6r>0", "1d6r>=1", "4dF!", "4dFr1", "1d20+5>>3", "1d20+5<<3", "(1d20)>>3",
    "1d20+1000001", "&1000001", "(" * 21 + "1d6" + ")" * 21,
]


@pytest.mark.parametrize("text", ROLLS)
def test_parse_valid_rolls(text: str) -> None:
    request = parse_roll(text)
    assert request is not None
    assert request.has_dice is True
    assert request.forced is False


@pytest.mark.parametrize("text", NOT_ROLLS)
def test_parse_not_a_roll_returns_none(text: str) -> None:
    assert parse_roll(text) is None


@pytest.mark.parametrize("text", PARSE_ERRORS)
def test_parse_limit_violations_raise(text: str) -> None:
    with pytest.raises(DiceParseError) as info:
        parse_roll(text)
    message = str(info.value)
    assert message
    assert "\n" not in message


def test_parse_error_is_value_error() -> None:
    assert issubclass(DiceParseError, ValueError)


@pytest.mark.parametrize(
    "text",
    ["1d100", "100d6", "1d1000", "1d2", "20#d20", "5#100d6", "&1000000", "(" * 20 + "1d6" + ")" * 20,
     "1d6!2", "1d6!6", "1d6r<=5", "4dF", "1d20+1000000"],
)
def test_parse_limit_boundaries_are_accepted(text: str) -> None:
    assert parse_roll(text) is not None


def test_parse_case_insensitive() -> None:
    assert parse_roll("4D6KH3").expression == "4d6kh3"  # type: ignore[union-attr]
    assert parse_roll("4D6K3NS") is not None
    assert parse_roll("D%") is not None


def test_parse_syntax_is_checked_before_limits() -> None:
    # `0d6abc` não casa com a gramática: devolve None, não erro de limite
    assert parse_roll("0d6abc") is None


def test_parse_no_dice_without_ampersand_is_none_before_limits() -> None:
    assert parse_roll("21#2+2") is None


# --------------------------------------------------------------------------- #
# parse_roll: `&`, require_dice, repeat
# --------------------------------------------------------------------------- #


def test_parse_ampersand_forces_math() -> None:
    request = parse_roll("&2+2")
    assert request is not None
    assert request.has_dice is False
    assert request.forced is True
    assert request.repeat == 1
    assert request.comment == ""
    assert request.expression == "2 + 2"


def test_parse_ampersand_with_spaces_and_parentheses() -> None:
    request = parse_roll("& (3+1)*2")
    assert request is not None
    assert request.has_dice is False
    assert request.forced is True
    assert request.expression == "(3 + 1) * 2"


def test_parse_ampersand_with_dice() -> None:
    request = parse_roll("&1d20")
    assert request is not None
    assert request.has_dice is True
    assert request.forced is True


def test_parse_require_dice_false_accepts_pure_math() -> None:
    request = parse_roll("2+2", require_dice=False)
    assert request is not None
    assert request.has_dice is False
    assert request.forced is False
    assert request.expression == "2 + 2"
    number = parse_roll("10", require_dice=False)
    assert number is not None and number.has_dice is False


@pytest.mark.parametrize("text", ["", "oi", "1d20abc", "&", "(1d6"])
def test_parse_require_dice_false_still_none_for_non_syntax(text: str) -> None:
    assert parse_roll(text, require_dice=False) is None


def test_parse_require_dice_false_keeps_limits() -> None:
    with pytest.raises(DiceParseError):
        parse_roll("0d6", require_dice=False)


def test_parse_repeat() -> None:
    assert parse_roll("2#d20").repeat == 2  # type: ignore[union-attr]
    assert parse_roll("20#d20").repeat == 20  # type: ignore[union-attr]
    assert parse_roll("d20").repeat == 1  # type: ignore[union-attr]


def test_parse_request_is_immutable() -> None:
    request = parse_roll("1d20")
    assert request is not None
    with pytest.raises(Exception):
        request.repeat = 5  # type: ignore[misc]


# --------------------------------------------------------------------------- #
# parse_roll: forma canônica
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1d20", "1d20"),
        ("d20", "1d20"),
        ("D20", "1d20"),
        ("d%", "1d100"),
        ("2d%", "2d100"),
        ("4dF", "4dF"),
        ("dF", "1dF"),
        ("4D6K3", "4d6kh3"),
        ("4d6k3", "4d6kh3"),
        ("4d6kh3", "4d6kh3"),
        ("4d6kl3", "4d6kl3"),
        ("4d6d1", "4d6dl1"),
        ("4d6dl1", "4d6dl1"),
        ("4d6dh1", "4d6dh1"),
        ("2d6r", "2d6r1"),
        ("2d6r1", "2d6r1"),
        ("2d6r=3", "2d6r3"),
        ("2d6r3", "2d6r3"),
        ("2d6r<3", "2d6r<3"),
        ("2d6r<=3", "2d6r<=3"),
        ("2d6r>=3", "2d6r>=3"),
        ("2d6r>3", "2d6r>3"),
        ("2d6ro", "2d6ro1"),
        ("2d6ro<3", "2d6ro<3"),
        ("1d6!", "1d6!"),
        ("2d6!3", "2d6!3"),
        ("10d3k5!", "10d3!kh5"),
        ("10d3!k5", "10d3!kh5"),
        ("3d6ns", "3d6ns"),
        ("4d6nskh3r1!", "4d6!r1kh3ns"),
        ("(2d6+4)*2", "(2d6 + 4) * 2"),
        ("(2d6+4)*2", "(2d6 + 4) * 2"),
        ("1d20*( 1+2 )", "1d20 * (1 + 2)"),
        ("3d10>=7", "3d10 >= 7"),
        ("3d10 <= 7", "3d10 <= 7"),
        ("3d10>7", "3d10 > 7"),
        ("3d10<7", "3d10 < 7"),
        ("3d10=7", "3d10 = 7"),
        ("3d10==7", "3d10 = 7"),
        ("10d6>>4", "10d6 >> 4"),
        ("10d6<<4", "10d6 << 4"),
        ("-1d6+10", "-1d6 + 10"),
        ("2d6 + 3", "2d6 + 3"),
        ("  2d6+3  ", "2d6 + 3"),
        ("2d6\t+\t3", "2d6 + 3"),
        ("1d20+5>=15", "1d20 + 5 >= 15"),
        ("1d20-1d4", "1d20 - 1d4"),
        ("1d20*2/3", "1d20 * 2 / 3"),
        ("1d20+5 ataque", "1d20 + 5"),
    ],
)
def test_parse_canonical_expression(text: str, expected: str) -> None:
    request = parse_roll(text)
    assert request is not None
    assert request.expression == expected


# --------------------------------------------------------------------------- #
# parse_roll: comentários
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("text", "expression", "comment"),
    [
        ("1d20 ataque", "1d20", "ataque"),
        ("1d20+5 # no goblin", "1d20 + 5", "no goblin"),
        ("1d20#fogo", "1d20", "fogo"),
        ("1d20 - teste", "1d20", "- teste"),
        ("1d20\nsegunda linha", "1d20", "segunda linha"),
        ("1d20 ATAQUE Forte", "1d20", "ATAQUE Forte"),
        ("1d20   muitos     espaços   ", "1d20", "muitos espaços"),
        ("1d20 a\tb\nc", "1d20", "a b c"),
        ("1d20 # \n  depois", "1d20", "depois"),
        ("1d20 `fogo`", "1d20", "'fogo'"),
        ("2#d20 ataque", "1d20", "ataque"),
        ("&2+2 soma", "2 + 2", "soma"),
    ],
)
def test_parse_comments(text: str, expression: str, comment: str) -> None:
    request = parse_roll(text)
    assert request is not None
    assert request.comment == comment
    if "#" not in text.split(" ")[0]:  # `2#d20` embute a repetição na expressão; não testada
        assert request.expression == expression


@pytest.mark.parametrize("text", ["1d20", "1d20 ", "1d20\n", "1d20 #", "1d20 #  "])
def test_parse_no_comment(text: str) -> None:
    request = parse_roll(text)
    assert request is not None
    assert request.comment == ""


def test_parse_comment_cut_at_100_with_ellipsis() -> None:
    request = parse_roll("1d20 " + "a" * 150)
    assert request is not None
    assert request.comment == "a" * 99 + "…"
    assert len(request.comment) == MAX_COMMENT_LENGTH


def test_parse_comment_of_exactly_100_is_kept() -> None:
    request = parse_roll("1d20 " + "b" * 100)
    assert request is not None
    assert request.comment == "b" * 100


def test_parse_comment_cut_happens_after_collapsing_spaces() -> None:
    request = parse_roll("1d20 " + ("c " * 30) + "fim")
    assert request is not None
    assert request.comment == ("c " * 30) + "fim"


# --------------------------------------------------------------------------- #
# roll: exemplos de referência da tabela 3.2.5
# --------------------------------------------------------------------------- #

REFERENCE = [
    ("2d20", [14, 20], "` 34 ` ⟵ [**20**, 14] 2d20"),
    ("d20+5", [14], "` 19 ` ⟵ [14] 1d20 + 5"),
    ("4d6kh3", [3, 6, 1, 5], "` 14 ` ⟵ [**6**, 5, 3, ~~1~~] 4d6kh3"),
    ("2d20kl1", [20, 7], "` 7 ` ⟵ [~~20~~, 7] 2d20kl1"),
    ("2d20kh1", [20, 20], "` 20 ` ⟵ [**20**, ~~20~~] 2d20kh1"),
    ("4d6d1", [1, 1, 6, 4], "` 11 ` ⟵ [**6**, 4, **1**, ~~1~~] 4d6dl1"),
    ("1d6!", [6, 6, 2], "` 14 ` ⟵ [**6**, **6**, 2] 1d6!"),
    ("2d6!", [6, 3, 6, 1], "` 16 ` ⟵ [**6**, **6**, 3, **1**] 2d6!"),
    ("2d6r1", [1, 4, 5], "` 9 ` ⟵ [5, 4, ~~1~~] 2d6r1"),
    ("3d6ns", [2, 6, 4], "` 12 ` ⟵ [2, **6**, 4] 3d6ns"),
    ("3d10>=7", [10, 3, 8], "` 2 sucessos ` ⟵ [**10**, **8**, 3] 3d10 >= 7"),
    ("1d20+5>=15", [14], "` 19 ` ⟵ [14] 1d20 + 5 >= 15 → **Sucesso!**"),
    ("(2d6+4)*2", [3, 4], "` 22 ` ⟵ ([4, 3] 2d6 + 4) * 2"),
    ("4dF", [1, -1, 0, 1], "` 1 ` ⟵ [+, +, 0, -] 4dF"),
    ("&2+2", [], "` 4 ` ⟵ 2 + 2"),
    ("1d20 ataque", [17], "'ataque', ` 17 ` ⟵ [17] 1d20"),
    ("2#d20", [1, 13], "` 1 ` ⟵ [**1**] 1d20\n` 13 ` ⟵ [13] 1d20"),
]


@pytest.mark.parametrize(("text", "values", "expected"), REFERENCE, ids=[r[0] for r in REFERENCE])
def test_reference_examples(text: str, values: list[int], expected: str) -> None:
    assert text_of(text, values) == expected


REFERENCE_CALLS = [
    ("2d20", [14, 20], [(1, 20), (1, 20)]),
    ("d20+5", [14], [(1, 20)]),
    ("4d6kh3", [3, 6, 1, 5], [(1, 6)] * 4),
    ("1d6!", [6, 6, 2], [(1, 6)] * 3),
    ("2d6r1", [1, 4, 5], [(1, 6)] * 3),
    ("4dF", [1, -1, 0, 1], [(-1, 1)] * 4),
    ("d%", [57], [(1, 100)]),
    ("&2+2", [], []),
    ("1d20+1d6", [3, 5], [(1, 20), (1, 6)]),
    ("2#d20", [1, 13], [(1, 20), (1, 20)]),
    ("3d1000", [1, 2, 3], [(1, 1000)] * 3),
]


@pytest.mark.parametrize(("text", "values", "calls"), REFERENCE_CALLS, ids=[c[0] for c in REFERENCE_CALLS])
def test_randint_calls_count_and_arguments(
    text: str, values: list[int], calls: list[tuple[int, int]]
) -> None:
    _, rng = run(text, values)
    assert rng.calls == calls
    assert rng.consumed_all


# --------------------------------------------------------------------------- #
# roll: estrutura do resultado
# --------------------------------------------------------------------------- #


def test_outcome_structure_simple() -> None:
    outcome, _ = run("d20+5", [14])
    assert isinstance(outcome, RollOutcome)
    assert outcome.comment == ""
    assert outcome.has_dice is True
    assert len(outcome.lines) == 1
    line = outcome.lines[0]
    assert line.total == 19
    assert line.expression == "1d20 + 5"
    assert line.breakdown == "[14] 1d20 + 5"
    assert line.successes is None
    assert line.passed is None
    assert len(line.terms) == 1
    term = line.terms[0]
    assert term.notation == "1d20"
    assert term.value == 14
    assert dice_values(term) == [14]


def test_outcome_carries_comment_and_has_dice() -> None:
    outcome, _ = run("1d20 ataque", [3])
    assert outcome.comment == "ataque"
    assert outcome.has_dice is True
    math_only, _ = run("&2+2 soma", [])
    assert math_only.has_dice is False
    assert math_only.comment == "soma"
    assert math_only.lines[0].terms == ()


def test_outcome_lines_match_repeat() -> None:
    outcome, rng = run("3#2d6", [1, 2, 3, 4, 5, 6])
    assert len(outcome.lines) == 3
    assert [dice_values(line.terms[0]) for line in outcome.lines] == [[1, 2], [3, 4], [5, 6]]
    assert [line.total for line in outcome.lines] == [3, 7, 11]
    assert rng.calls == [(1, 6)] * 6


def test_terms_are_in_text_order() -> None:
    outcome, _ = run("1d6+1d20+2d4", [3, 12, 1, 4])
    line = outcome.lines[0]
    assert [t.notation for t in line.terms] == ["1d6", "1d20", "2d4"]
    assert [t.value for t in line.terms] == [3, 12, 5]
    assert line.total == 20
    assert line.expression == "1d6 + 1d20 + 2d4"


def test_terms_left_to_right_even_with_precedence_and_parentheses() -> None:
    _, rng = run("1d4*(1d6+1d8)", [2, 3, 5])
    assert rng.calls == [(1, 4), (1, 6), (1, 8)]


def test_term_value_is_sum_of_kept() -> None:
    outcome, _ = run("4d6kh3", [3, 6, 1, 5])
    term = outcome.lines[0].terms[0]
    assert term.notation == "4d6kh3"
    assert term.value == 14
    assert dice_values(term) == [3, 6, 1, 5]  # ordem de geração
    assert kept_flags(term) == [True, True, False, True]
    assert bold_flags(term) == [False, True, False, False]


def test_models_are_frozen() -> None:
    outcome, _ = run("1d20", [5])
    line = outcome.lines[0]
    with pytest.raises(Exception):
        outcome.comment = "x"  # type: ignore[misc]
    with pytest.raises(Exception):
        line.total = 1  # type: ignore[misc]
    with pytest.raises(Exception):
        line.terms[0].value = 1  # type: ignore[misc]
    with pytest.raises(Exception):
        line.terms[0].dice[0].kept = False  # type: ignore[misc]


def test_die_result_defaults() -> None:
    die = DieResult(value=3)
    assert die.kept is True
    assert die.highlighted is False


def test_roll_without_rng_stays_in_range() -> None:
    request = parse_roll("4d6kh3")
    assert request is not None
    for _ in range(50):
        outcome = roll(request)
        term = outcome.lines[0].terms[0]
        assert len(term.dice) == 4
        assert all(1 <= d.value <= 6 for d in term.dice)
        assert sum(d.value for d in term.dice if d.kept) == term.value
        assert 3 <= outcome.lines[0].total <= 18


def test_roll_with_real_seeded_rng_is_reproducible() -> None:
    request = parse_roll("10d6")
    assert request is not None
    first = roll(request, random.Random(7))
    second = roll(request, random.Random(7))
    assert first == second


# --------------------------------------------------------------------------- #
# roll: destaque (negrito)
# --------------------------------------------------------------------------- #


def test_highlight_natural_max_and_min() -> None:
    outcome, _ = run("4d6", [1, 6, 3, 5])
    assert bold_flags(outcome.lines[0].terms[0]) == [True, True, False, False]


def test_highlight_d20_extremes_only() -> None:
    outcome, _ = run("3d20", [20, 1, 10])
    assert bold_flags(outcome.lines[0].terms[0]) == [True, True, False]


def test_highlight_never_on_dropped_or_replaced_dice() -> None:
    outcome, _ = run("2d6kl1", [6, 2])
    term = outcome.lines[0].terms[0]
    assert kept_flags(term) == [False, True]
    assert bold_flags(term) == [False, False]
    assert format_outcome(outcome) == "` 2 ` ⟵ [~~6~~, 2] 2d6kl1"


def test_fate_dice_are_never_highlighted() -> None:
    outcome, _ = run("4dF", [1, -1, 0, 1])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [1, -1, 0, 1]
    assert bold_flags(term) == [False] * 4
    assert term.value == 1


def test_fate_display_symbols_and_order() -> None:
    assert text_of("4dF", [-1, -1, 0, -1]) == "` -3 ` ⟵ [0, -, -, -] 4dF"
    assert text_of("4dF", [1, 1, 1, 1]) == "` 4 ` ⟵ [+, +, +, +] 4dF"


def test_percentile_die() -> None:
    assert text_of("d%", [57]) == "` 57 ` ⟵ [57] 1d100"
    assert text_of("d%", [100]) == "` 100 ` ⟵ [**100**] 1d100"
    assert text_of("d%", [1]) == "` 1 ` ⟵ [**1**] 1d100"


# --------------------------------------------------------------------------- #
# roll: keep / drop
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("text", "values", "kept", "value"),
    [
        ("4d6kh3", [3, 6, 1, 5], [True, True, False, True], 14),
        ("4d6k3", [3, 6, 1, 5], [True, True, False, True], 14),
        ("4d6kl2", [3, 6, 1, 5], [True, False, True, False], 4),
        ("4d6dh1", [3, 6, 1, 5], [True, False, True, True], 9),
        ("4d6dl2", [3, 6, 1, 5], [False, True, False, True], 11),
        ("4d6d1", [3, 6, 1, 5], [True, True, False, True], 14),
        ("2d6kh5", [3, 6], [True, True], 9),
        ("2d6kl5", [3, 6], [True, True], 9),
        ("2d6dl5", [3, 6], [False, False], 0),
        ("2d6dh9", [3, 6], [False, False], 0),
        ("2d6dl2", [3, 6], [False, False], 0),
        ("3d6kh1", [4, 4, 4], [True, False, False], 4),
        ("3d6kl1", [4, 4, 4], [True, False, False], 4),
        ("3d6kh2", [4, 4, 4], [True, True, False], 8),
        ("3d6dl1", [4, 4, 4], [True, True, False], 8),
        ("3d6dh1", [4, 4, 4], [True, True, False], 8),
        ("4d6kh2", [2, 5, 2, 5], [False, True, False, True], 10),
        ("4d6kl2", [2, 5, 2, 5], [True, False, True, False], 4),
    ],
)
def test_keep_drop(text: str, values: list[int], kept: list[bool], value: int) -> None:
    outcome, rng = run(text, values)
    assert rng.consumed_all
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == values  # sem reroll/explosão: ordem de geração
    assert kept_flags(term) == kept
    assert term.value == value
    assert outcome.lines[0].total == value


def test_keep_drop_ties_drop_the_last_generated_first() -> None:
    outcome, _ = run("2d20kh1", [20, 20])
    assert kept_flags(outcome.lines[0].terms[0]) == [True, False]
    outcome, _ = run("2d20kl1", [7, 7])
    assert kept_flags(outcome.lines[0].terms[0]) == [True, False]


def test_keep_drop_with_ns_displays_generation_order() -> None:
    assert text_of("4d6kh3ns", [3, 6, 1, 5]) == "` 14 ` ⟵ [3, **6**, ~~1~~, 5] 4d6kh3ns"


def test_keep_drop_after_explosion() -> None:
    outcome, rng = run("2d6!kh2", [6, 3, 6, 1])
    term = outcome.lines[0].terms[0]
    assert rng.calls == [(1, 6)] * 4
    assert dice_values(term) == [6, 3, 6, 1]
    assert kept_flags(term) == [True, False, True, False]
    assert term.value == 12


# --------------------------------------------------------------------------- #
# roll: explosão
# --------------------------------------------------------------------------- #


def test_explosion_chain() -> None:
    outcome, rng = run("1d6!", [6, 6, 2])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [6, 6, 2]
    assert term.value == 14
    assert rng.calls == [(1, 6)] * 3


def test_explosion_processes_queue_in_generation_order() -> None:
    # dados iniciais 5,3; o 5 explode (6) e o 6 explode (2)
    outcome, rng = run("2d6!5", [5, 3, 6, 2])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [5, 3, 6, 2]
    assert term.value == 16
    assert rng.consumed_all


def test_explosion_does_not_happen_below_threshold() -> None:
    outcome, rng = run("2d6!5", [4, 3])
    assert dice_values(outcome.lines[0].terms[0]) == [4, 3]
    assert len(rng.calls) == 2


def test_explosion_threshold_two_on_d6() -> None:
    outcome, _ = run("1d6!2", [2, 3, 1])
    assert dice_values(outcome.lines[0].terms[0]) == [2, 3, 1]
    assert outcome.lines[0].terms[0].value == 6


def test_explosion_cap_is_max_explosions_extra_dice() -> None:
    outcome, rng = run("1d6!", [], default=6)
    term = outcome.lines[0].terms[0]
    assert len(term.dice) == 1 + MAX_EXPLOSIONS
    assert len(rng.calls) == 1 + MAX_EXPLOSIONS
    assert term.value == 6 * (1 + MAX_EXPLOSIONS)


def test_explosion_extra_dice_are_not_rerolled() -> None:
    # r1 só vale para os dados iniciais; o extra que sai 1 fica
    outcome, rng = run("1d6!r1", [1, 6, 1])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [1, 6, 1]
    assert kept_flags(term) == [False, True, True]
    assert term.value == 7
    assert rng.consumed_all


def test_explosion_ignores_dice_replaced_by_reroll() -> None:
    # o 6 inicial é substituído pelo reroll (r6) e não pode explodir
    outcome, rng = run("1d6!r6", [6, 2])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [6, 2]
    assert kept_flags(term) == [False, True]
    assert term.value == 2
    assert rng.consumed_all


# --------------------------------------------------------------------------- #
# roll: reroll
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("text", "values", "kept", "value"),
    [
        ("1d6r1", [1, 5], [False, True], 5),
        ("1d6r", [1, 5], [False, True], 5),
        ("1d6r1", [1, 1, 1, 5], [False, False, False, True], 5),
        ("1d6r1", [3], [True], 3),
        ("1d6r3", [3, 4], [False, True], 4),
        ("1d6r=3", [3, 4], [False, True], 4),
        ("1d6r<3", [2, 5], [False, True], 5),
        ("1d6r<3", [2, 1, 6], [False, False, True], 6),
        ("1d6r<=2", [1, 2, 3], [False, False, True], 3),
        ("1d6r>4", [5, 6, 2], [False, False, True], 2),
        ("1d6r>=5", [6, 2], [False, True], 2),
        ("1d6r>=5", [4], [True], 4),
        ("2d6r1", [1, 1, 3, 4], [False, False, True, True], 7),
        ("2d6r1", [4, 1, 5], [True, False, True], 9),
    ],
)
def test_reroll(text: str, values: list[int], kept: list[bool], value: int) -> None:
    outcome, rng = run(text, values)
    term = outcome.lines[0].terms[0]
    assert rng.consumed_all
    assert dice_values(term) == values  # cada reroll entra no fim da tupla
    assert kept_flags(term) == kept
    assert term.value == value


def test_reroll_runs_after_all_initial_dice_and_appends_at_end() -> None:
    outcome, rng = run("2d6r1", [1, 4, 5])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [1, 4, 5]
    assert kept_flags(term) == [False, True, True]
    assert rng.calls == [(1, 6)] * 3


def test_reroll_once_does_not_repeat() -> None:
    outcome, rng = run("1d6ro<3", [1, 2])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [1, 2]
    assert kept_flags(term) == [False, True]
    assert term.value == 2
    assert len(rng.calls) == 2


def test_reroll_once_handles_each_die_once() -> None:
    outcome, rng = run("2d6ro<3", [1, 2, 2, 5])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [1, 2, 2, 5]
    assert kept_flags(term) == [False, False, True, True]
    assert term.value == 7
    assert rng.consumed_all


def test_reroll_once_default_condition_is_one() -> None:
    outcome, _ = run("1d6ro", [1, 1])
    assert kept_flags(outcome.lines[0].terms[0]) == [False, True]
    assert outcome.lines[0].terms[0].value == 1


def test_reroll_cap_per_die() -> None:
    outcome, rng = run("1d6r1", [], default=1)
    term = outcome.lines[0].terms[0]
    assert len(rng.calls) == 1 + MAX_REROLLS
    assert len(term.dice) == 1 + MAX_REROLLS
    assert sum(1 for d in term.dice if d.kept) == 1
    assert term.value == 1


def test_reroll_then_keep() -> None:
    outcome, _ = run("2d6r1kh1", [1, 4, 5])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [1, 4, 5]
    assert kept_flags(term) == [False, False, True]
    assert term.value == 5


def test_reroll_display_strikes_replaced_without_bold() -> None:
    assert text_of("1d6r1", [1, 6]) == "` 6 ` ⟵ [**6**, ~~1~~] 1d6r1"


# --------------------------------------------------------------------------- #
# roll: contagem de sucessos
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("op", "expected"),
    [(">=", 2), (">>", 2), ("<=", 2), ("<<", 2), (">", 1), ("<", 1), ("=", 1), ("==", 1)],
)
def test_success_counting_all_operators(op: str, expected: int) -> None:
    outcome, rng = run(f"3d10{op}5", [5, 3, 8])
    assert rng.consumed_all
    line = outcome.lines[0]
    assert line.successes == expected
    assert line.total == expected
    assert line.passed is None
    assert capture_value(outcome) == expected


def test_success_counting_double_arrows_match_single() -> None:
    assert text_of("3d10>>7", [10, 3, 8]) == "` 2 sucessos ` ⟵ [**10**, **8**, 3] 3d10 >> 7"
    assert text_of("3d10<<3", [1, 3, 5]) == "` 2 sucessos ` ⟵ [5, **3**, **1**] 3d10 << 3"


def test_success_counting_singular_and_zero() -> None:
    assert text_of("3d10>=7", [10, 3, 2]) == "` 1 sucesso ` ⟵ [**10**, 3, 2] 3d10 >= 7"
    assert text_of("3d10>=7", [1, 3, 2]) == "` 0 sucessos ` ⟵ [3, 2, 1] 3d10 >= 7"


def test_success_counting_highlights_only_successes() -> None:
    outcome, _ = run("3d10>=7", [10, 1, 8])
    assert bold_flags(outcome.lines[0].terms[0]) == [True, False, True]
    outcome, _ = run("3d10>=7", [7, 10, 1])
    assert bold_flags(outcome.lines[0].terms[0]) == [True, True, False]  # o 1 natural não vira negrito


def test_success_counting_term_value_is_success_count() -> None:
    outcome, _ = run("3d10>=7", [10, 3, 8])
    assert outcome.lines[0].terms[0].value == 2


def test_success_counting_ignores_dropped_dice() -> None:
    outcome, rng = run("4d10kh2>=8", [9, 8, 10, 1])
    line = outcome.lines[0]
    assert rng.consumed_all
    assert line.successes == 2
    assert kept_flags(line.terms[0]) == [True, False, True, False]
    assert bold_flags(line.terms[0]) == [True, False, True, False]
    assert format_outcome(outcome) == (
        "` 2 sucessos ` ⟵ [**10**, **9**, ~~8~~, ~~1~~] 4d10kh2 >= 8"
    )


def test_success_counting_with_explosion() -> None:
    outcome, _ = run("2d6!>=5", [6, 2, 3])
    line = outcome.lines[0]
    assert dice_values(line.terms[0]) == [6, 2, 3]
    assert line.successes == 1


def test_success_counting_in_repeat_lines() -> None:
    outcome, _ = run("2#3d10>=7", [10, 3, 8, 1, 2, 3])
    assert [line.successes for line in outcome.lines] == [2, 0]
    assert format_outcome(outcome).split("\n")[1].startswith("` 0 sucessos ` ⟵ ")


# --------------------------------------------------------------------------- #
# roll: comparação de total
# --------------------------------------------------------------------------- #


def test_total_comparison_success_and_failure() -> None:
    outcome, _ = run("1d20+5>=15", [14])
    line = outcome.lines[0]
    assert line.total == 19
    assert line.passed is True
    assert line.successes is None
    outcome, _ = run("1d20+5>=15", [3])
    line = outcome.lines[0]
    assert line.total == 8
    assert line.passed is False
    assert format_outcome(outcome) == "` 8 ` ⟵ [3] 1d20 + 5 >= 15 → **Falha!**"


@pytest.mark.parametrize(
    ("op", "roll_value", "passed"),
    [
        (">", 11, True), (">", 10, False),
        (">=", 10, True), (">=", 9, False),
        ("<", 9, True), ("<", 10, False),
        ("<=", 10, True), ("<=", 11, False),
        ("=", 10, True), ("=", 11, False),
        ("==", 10, True), ("==", 11, False),
    ],
)
def test_total_comparison_operators(op: str, roll_value: int, passed: bool) -> None:
    outcome, _ = run(f"1d20+0{op}10", [roll_value])
    line = outcome.lines[0]
    assert line.passed is passed
    assert line.total == roll_value
    assert line.successes is None
    assert format_line(line).endswith("**Sucesso!**" if passed else "**Falha!**")


def test_total_comparison_with_parenthesized_term() -> None:
    outcome, _ = run("(2d6)>=7", [3, 4])
    line = outcome.lines[0]
    assert line.passed is True
    assert line.successes is None
    assert line.total == 7
    assert format_outcome(outcome) == "` 7 ` ⟵ ([4, 3] 2d6) >= 7 → **Sucesso!**"


def test_total_comparison_in_pure_math() -> None:
    outcome, _ = run("&10>=10", [])
    line = outcome.lines[0]
    assert line.passed is True
    assert line.successes is None
    assert outcome.has_dice is False


def test_total_comparison_per_repeat_line() -> None:
    outcome, _ = run("2#1d20+0>=10", [15, 4])
    assert [line.passed for line in outcome.lines] == [True, False]
    lines = format_outcome(outcome).split("\n")
    assert lines[0].endswith("**Sucesso!**")
    assert lines[1].endswith("**Falha!**")


# --------------------------------------------------------------------------- #
# roll: aritmética
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("text", "total"),
    [
        ("&2+3*4", 14),
        ("&2*3+4", 10),
        ("&(2+3)*4", 20),
        ("&10-4-3", 3),
        ("&100/10/5", 2),
        ("&-5+2", -3),
        ("&--3", 3),
        ("&-(2+3)", -5),
        ("&2*-3", -6),
        ("&10-2*3", 4),
        ("&((1+2)*(3+4))", 21),
        ("&1000000", 1_000_000),
        ("&1.5+1", 2.5),
        ("&7/2", 3.5),
        ("&8/2", 4),
        ("&1/4", 0.25),
    ],
)
def test_arithmetic_totals(text: str, total: float) -> None:
    outcome, rng = run(text, [])
    assert rng.calls == []
    assert outcome.has_dice is False
    assert outcome.lines[0].total == pytest.approx(total)


def test_arithmetic_with_dice_and_precedence() -> None:
    outcome, _ = run("1d20+2*1d6", [10, 4])
    assert outcome.lines[0].total == 18
    outcome, _ = run("(1d20+2)*1d6", [10, 4])
    assert outcome.lines[0].total == 48


def test_unary_minus_on_dice() -> None:
    outcome, _ = run("-1d6+10", [4])
    assert outcome.lines[0].total == 6
    assert outcome.lines[0].expression == "-1d6 + 10"
    assert format_outcome(outcome).startswith("` 6 ` ⟵ ")


def test_division_is_real() -> None:
    outcome, _ = run("1d20/2", [15])
    assert outcome.lines[0].total == 7.5
    assert format_outcome(outcome) == "` 7.5 ` ⟵ [15] 1d20 / 2"
    assert text_of("&10/3", []) == "` 3.33 ` ⟵ 10 / 3"
    assert text_of("&8/2", []) == "` 4 ` ⟵ 8 / 2"


@pytest.mark.parametrize("text", ["&1/0", "&1/(1-1)", "1d20/0", "&5/(2-2)*3"])
def test_division_by_zero_raises(text: str) -> None:
    with pytest.raises(DiceParseError):
        request = parse_roll(text)
        assert request is not None
        roll(request, ScriptedRng([], default=1))  # type: ignore[arg-type]


def test_division_by_zero_dice_result() -> None:
    request = parse_roll("10/(1d6-1d6)")
    assert request is not None
    with pytest.raises(DiceParseError):
        roll(request, ScriptedRng([4, 4]))  # type: ignore[arg-type]


def test_arithmetic_literal_display() -> None:
    assert text_of("&1.5+1", []) == "` 2.5 ` ⟵ 1.5 + 1"


# --------------------------------------------------------------------------- #
# roll: repetição N#
# --------------------------------------------------------------------------- #


def test_repeat_lines_are_independent() -> None:
    outcome, rng = run("2#d20", [1, 13])
    assert len(outcome.lines) == 2
    assert [line.total for line in outcome.lines] == [1, 13]
    assert rng.calls == [(1, 20), (1, 20)]
    assert bold_flags(outcome.lines[0].terms[0]) == [True]
    assert bold_flags(outcome.lines[1].terms[0]) == [False]


def test_repeat_with_comment_has_comment_on_its_own_first_line() -> None:
    outcome, _ = run("2#d20 ataque", [1, 13])
    assert format_outcome(outcome) == (
        "'ataque'\n` 1 ` ⟵ [**1**] 1d20\n` 13 ` ⟵ [13] 1d20"
    )


def test_repeat_many() -> None:
    outcome, rng = run("20#d20", list(range(1, 21)))
    assert len(outcome.lines) == 20
    assert [line.total for line in outcome.lines] == list(range(1, 21))
    assert rng.consumed_all


def test_repeat_math_only_has_n_lines() -> None:
    outcome, _ = run("&3#2+2", [])
    assert len(outcome.lines) == 3
    assert all(line.total == 4 for line in outcome.lines)


def test_repeat_with_keep_drop_each_line_applies_independently() -> None:
    outcome, _ = run("2#4d6kh3", [3, 6, 1, 5, 2, 2, 2, 2])
    assert [line.total for line in outcome.lines] == [14, 6]


# --------------------------------------------------------------------------- #
# capture_value
# --------------------------------------------------------------------------- #


def test_capture_dice_total() -> None:
    outcome, _ = run("d20", [14])
    assert capture_value(outcome) == 14


def test_capture_success_count() -> None:
    outcome, _ = run("3d10>=7", [10, 3, 8])
    assert capture_value(outcome) == 2
    outcome, _ = run("3d10>=7", [1, 1, 1])
    assert capture_value(outcome) == 0


def test_capture_total_comparison_uses_total() -> None:
    outcome, _ = run("1d20+5>=15", [3])
    assert capture_value(outcome) == 8


def test_capture_floors_division() -> None:
    outcome, _ = run("1d20/3", [10])
    assert capture_value(outcome) == 3
    outcome, _ = run("1d20/2", [15])
    assert capture_value(outcome) == 7


def test_capture_floor_of_negative_fraction() -> None:
    outcome, _ = run("1d6/2-5", [3])
    assert outcome.lines[0].total == -3.5
    assert capture_value(outcome) == math.floor(-3.5) == -4


def test_capture_negative_integer() -> None:
    outcome, _ = run("1d6-10", [3])
    assert capture_value(outcome) == -7


def test_capture_fate() -> None:
    outcome, _ = run("4dF", [1, -1, 0, 1])
    assert capture_value(outcome) == 1


def test_capture_pure_math_is_none() -> None:
    outcome, _ = run("&2+2", [])
    assert capture_value(outcome) is None
    outcome, _ = run("2+2", [], require_dice=False)
    assert capture_value(outcome) is None
    outcome, _ = run("&7/2", [])
    assert capture_value(outcome) is None


def test_capture_forced_with_dice_is_captured() -> None:
    outcome, _ = run("&1d20", [11])
    assert capture_value(outcome) == 11


def test_capture_repeat_uses_last_line() -> None:
    outcome, _ = run("2#d20", [1, 13])
    assert capture_value(outcome) == 13
    outcome, _ = run("2#3d10>=7", [10, 9, 8, 1, 2, 3])
    assert capture_value(outcome) == 0


def test_capture_return_type_is_int() -> None:
    outcome, _ = run("1d20/3", [10])
    assert isinstance(capture_value(outcome), int)


# --------------------------------------------------------------------------- #
# format_number
# --------------------------------------------------------------------------- #


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (4, "4"),
        (0, "0"),
        (-7, "-7"),
        (1_000_000, "1000000"),
        (4.0, "4"),
        (-2.0, "-2"),
        (100.0, "100"),
        (0.0, "0"),
        (3.5, "3.5"),
        (-3.5, "-3.5"),
        (10 / 3, "3.33"),
        (1 / 3, "0.33"),
        (0.25, "0.25"),
        (0.1 + 0.2, "0.3"),
        (2.5, "2.5"),
    ],
)
def test_format_number(value: int | float, expected: str) -> None:
    assert format_number(value) == expected


# --------------------------------------------------------------------------- #
# format_line
# --------------------------------------------------------------------------- #


def test_format_line_plain() -> None:
    line = make_line(total=19, expression="1d20 + 5", breakdown="[14] 1d20 + 5")
    assert format_line(line) == "` 19 ` ⟵ [14] 1d20 + 5"


def test_format_line_uses_format_number() -> None:
    line = make_line(total=3.5, expression="7 / 2", breakdown="7 / 2")
    assert format_line(line) == "` 3.5 ` ⟵ 7 / 2"
    line = make_line(total=4.0, expression="8 / 2", breakdown="8 / 2")
    assert format_line(line) == "` 4 ` ⟵ 8 / 2"


@pytest.mark.parametrize(
    ("successes", "label"), [(0, "0 sucessos"), (1, "1 sucesso"), (2, "2 sucessos"), (10, "10 sucessos")]
)
def test_format_line_successes(successes: int, label: str) -> None:
    line = make_line(total=successes, successes=successes, breakdown="[1] 3d10 >= 7")
    assert format_line(line) == f"` {label} ` ⟵ [1] 3d10 >= 7"


def test_format_line_passed() -> None:
    ok = make_line(total=19, breakdown="[14] 1d20 + 5 >= 15", passed=True)
    bad = make_line(total=8, breakdown="[3] 1d20 + 5 >= 15", passed=False)
    assert format_line(ok) == "` 19 ` ⟵ [14] 1d20 + 5 >= 15 → **Sucesso!**"
    assert format_line(bad) == "` 8 ` ⟵ [3] 1d20 + 5 >= 15 → **Falha!**"


# --------------------------------------------------------------------------- #
# format_outcome
# --------------------------------------------------------------------------- #


def line_for(total: int, expression: str = "4d6kh3", breakdown: str = "[**6**, 5, 3, ~~1~~] 4d6kh3") -> RollLine:
    return make_line(total=total, expression=expression, breakdown=breakdown)


def test_format_outcome_single_line() -> None:
    outcome = RollOutcome(lines=(line_for(14),))
    assert format_outcome(outcome) == "` 14 ` ⟵ [**6**, 5, 3, ~~1~~] 4d6kh3"


def test_format_outcome_single_line_with_comment() -> None:
    outcome = RollOutcome(lines=(line_for(14),), comment="ataque")
    assert format_outcome(outcome) == "'ataque', ` 14 ` ⟵ [**6**, 5, 3, ~~1~~] 4d6kh3"


def test_format_outcome_multiple_lines() -> None:
    outcome = RollOutcome(lines=(line_for(14), line_for(9)))
    assert format_outcome(outcome) == (
        "` 14 ` ⟵ [**6**, 5, 3, ~~1~~] 4d6kh3\n` 9 ` ⟵ [**6**, 5, 3, ~~1~~] 4d6kh3"
    )


def test_format_outcome_multiple_lines_with_comment() -> None:
    outcome = RollOutcome(lines=(line_for(14), line_for(9)), comment="fogo")
    assert format_outcome(outcome) == (
        "'fogo'\n` 14 ` ⟵ [**6**, 5, 3, ~~1~~] 4d6kh3\n` 9 ` ⟵ [**6**, 5, 3, ~~1~~] 4d6kh3"
    )


def test_format_outcome_math_only() -> None:
    assert text_of("&2+2", []) == "` 4 ` ⟵ 2 + 2"


def test_format_outcome_no_trailing_newline() -> None:
    outcome, _ = run("3#d20", [1, 2, 3])
    assert not format_outcome(outcome).endswith("\n")


def test_format_outcome_compact_mode_when_too_long() -> None:
    outcome = RollOutcome(lines=(line_for(14), line_for(9), line_for(7)))
    full = format_outcome(outcome)
    assert len(full) > 60
    compact = format_outcome(outcome, limit=60)
    assert compact == "` 14 ` ⟵ 4d6kh3\n` 9 ` ⟵ 4d6kh3\n` 7 ` ⟵ 4d6kh3"
    assert len(compact) <= 60


def test_format_outcome_compact_keeps_comment_line() -> None:
    outcome = RollOutcome(lines=(line_for(14), line_for(9), line_for(7)), comment="x")
    compact = format_outcome(outcome, limit=60)
    assert compact == "'x'\n` 14 ` ⟵ 4d6kh3\n` 9 ` ⟵ 4d6kh3\n` 7 ` ⟵ 4d6kh3"


def test_format_outcome_truncates_trailing_lines_with_ellipsis() -> None:
    outcome = RollOutcome(lines=tuple(line_for(i) for i in range(10, 20)))
    result = format_outcome(outcome, limit=40)
    assert len(result) <= 40
    lines = result.split("\n")
    assert lines[-1] == "…"
    kept = lines[:-1]
    assert kept
    assert kept == [f"` {i} ` ⟵ 4d6kh3" for i in range(10, 10 + len(kept))]


@pytest.mark.parametrize("limit", [2000, 500, 200, 100, 60, 40, 25])
def test_format_outcome_never_exceeds_limit(limit: int) -> None:
    outcome, _ = run("5#4d6kh3", [3, 6, 1, 5] * 5)
    assert len(format_outcome(outcome, limit=limit)) <= limit


def test_format_outcome_default_limit_is_message_limit() -> None:
    request = parse_roll("5#100d6")
    assert request is not None
    outcome = roll(request, ScriptedRng([], default=3))  # type: ignore[arg-type]
    assert len(format_outcome(outcome)) <= MESSAGE_LIMIT


def test_format_outcome_huge_comment_still_within_limit() -> None:
    request = parse_roll("5#100d6 " + "x" * 200)
    assert request is not None
    outcome = roll(request, ScriptedRng([], default=3))  # type: ignore[arg-type]
    assert len(format_outcome(outcome)) <= MESSAGE_LIMIT


def test_format_outcome_short_result_untouched_by_limit() -> None:
    outcome, _ = run("d20", [14])
    assert format_outcome(outcome, limit=2000) == "` 14 ` ⟵ [14] 1d20"


# =========================================================================== #
# v4 (contrato 3.2.6): critrange, ++/-- por dado, aro/daro/taro, Burning Wheel
# =========================================================================== #

V4_ROLLS = [
    "1d20c19", "4d6++1", "4d6--2", "2d6daro", "3d6taro", "4d6aro", "B4", "G3!", "W2", "3#B4",
    "4d6!--1",
]

V4_NOT_ROLLS = ["1d20c", "1d20++", "b4", "B", "B4+1", "2d6aroo", "b4 eu vou", "g3", "w2", "B4>=2"]

V4_PARSE_ERRORS = [
    "1d20c1", "1d20c21", "4d6kh3c5", "4d6dl1c5", "1d6aro", "3d6daro", "2d6taro", "2d6!daro",
    "2d6r1daro", "3d6kh2aro", "4dF++1", "4dF--1", "4dFc2", "2dFaro", "B0", "B101",
    "4d6c5c6", "4d6aroaro", "4d6++1000001", "4d6--1000001", "6#B100", "20#26d6aro",
]


@pytest.mark.parametrize("text", V4_ROLLS)
def test_v4_parse_valid_rolls(text: str) -> None:
    request = parse_roll(text)
    assert request is not None
    assert request.has_dice is True
    assert request.forced is False


@pytest.mark.parametrize("text", V4_NOT_ROLLS)
def test_v4_parse_not_a_roll_returns_none(text: str) -> None:
    assert parse_roll(text) is None


@pytest.mark.parametrize("text", V4_PARSE_ERRORS)
def test_v4_parse_errors_raise_single_line_message(text: str) -> None:
    with pytest.raises(DiceParseError) as info:
        parse_roll(text)
    assert str(info.value)
    assert "\n" not in str(info.value)


@pytest.mark.parametrize(
    "text",
    ["1d20c2", "1d20c20", "4d6++0", "4d6--0", "4d6++1000000", "4d6--1000000", "B100", "W1",
     "20#25d6aro", "2d6aro", "100d6aro", "4d6c6"],
)
def test_v4_parse_boundaries_are_accepted(text: str) -> None:
    assert parse_roll(text) is not None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1d20c19", "1d20c19"),
        ("1D20C19", "1d20c19"),
        ("4d6++1", "4d6++1"),
        ("4d6--2", "4d6--2"),
        ("4d6!--1", "4d6!--1"),
        ("2d6aro", "2d6aro"),
        ("2d6daro", "2d6daro"),
        ("3d6taro", "3d6taro"),
        ("4D6ARO", "4d6aro"),
        ("4d6ns--1c5r1!", "4d6!r1c5--1ns"),
        ("4d6c5aro", "4d6aroc5"),
        ("4d6ns--1aro", "4d6aro--1ns"),
        ("4d6--1c5", "4d6c5--1"),
        ("1d20--2", "1d20--2"),
        ("1d20 - -2", "1d20 - -2"),
        ("1d20-2", "1d20 - 2"),
        ("B4", "4d6 >> 4"),
        ("G3", "3d6 >> 3"),
        ("W2", "2d6 >> 2"),
        ("G3!", "3d6! >> 3"),
        ("B4!", "4d6! >> 4"),
        ("3#B4", "4d6 >> 4"),
        ("B4 teste de Força", "4d6 >> 4"),
        ("B4 # teste", "4d6 >> 4"),
    ],
)
def test_v4_canonical_expression(text: str, expected: str) -> None:
    request = parse_roll(text)
    assert request is not None
    assert request.expression == expected


def test_v4_burning_wheel_repeat_and_comment() -> None:
    request = parse_roll("3#B4")
    assert request is not None
    assert request.repeat == 3
    assert request.comment == ""
    request = parse_roll("B4 teste de Força")
    assert request is not None
    assert request.repeat == 1
    assert request.comment == "teste de Força"
    assert request.has_dice is True
    assert request.forced is False


def test_v4_burning_wheel_requires_uppercase_letter() -> None:
    for text in ("b4", "g3", "w2", "b4 eu vou", "b4!"):
        assert parse_roll(text) is None


def test_v4_burning_wheel_only_as_whole_expression() -> None:
    for text in ("B4+1", "B4>=2", "1+B4"):
        assert parse_roll(text) is None


def test_v4_per_die_minus_without_spaces_is_per_die_not_arithmetic() -> None:
    per_die = parse_roll("1d20--2")
    arithmetic = parse_roll("1d20 - -2")
    assert per_die is not None and arithmetic is not None
    assert per_die.expression == "1d20--2"
    assert arithmetic.expression == "1d20 - -2"


# --------------------------------------------------------------------------- #
# v4: roll — critrange
# --------------------------------------------------------------------------- #


def test_v4_critrange_example() -> None:
    assert text_of("2d20c19", [19, 7]) == "` 26 ` ⟵ [**19**, 7] 2d20c19"


def test_v4_critrange_bolds_values_at_or_above_threshold_and_natural_one() -> None:
    outcome, _ = run("4d20c19", [20, 19, 18, 1])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [20, 19, 18, 1]
    assert bold_flags(term) == [True, True, False, True]
    assert term.value == 58


def test_v4_critrange_without_it_only_max_would_be_bold() -> None:
    outcome, _ = run("2d20", [19, 7])
    assert bold_flags(outcome.lines[0].terms[0]) == [False, False]


def test_v4_critrange_threshold_equal_to_sides() -> None:
    outcome, _ = run("2d6c6", [6, 5])
    assert bold_flags(outcome.lines[0].terms[0]) == [True, False]


def test_v4_critrange_never_bolds_replaced_dice() -> None:
    outcome, _ = run("2d6r1c5", [1, 3, 6])
    term = outcome.lines[0].terms[0]
    assert kept_flags(term) == [False, True, True]
    assert bold_flags(term) == [False, False, True]


def test_v4_critrange_in_success_counting_follows_success_rule() -> None:
    assert text_of("3d10c9>=10", [9, 1, 10]) == "` 1 sucesso ` ⟵ [**10**, 9, 1] 3d10c9 >= 10"


# --------------------------------------------------------------------------- #
# v4: roll — ++N / --N por dado
# --------------------------------------------------------------------------- #


def test_v4_per_die_subtract_example() -> None:
    assert text_of("4d6--2", [3, 6, 1, 5]) == "` 7 ` ⟵ [**4**, 3, 1, **-1**] 4d6--2"


def test_v4_per_die_add() -> None:
    assert text_of("4d6++1", [3, 6, 1, 5]) == "` 19 ` ⟵ [**7**, 6, 4, **2**] 4d6++1"


def test_v4_per_die_applies_after_keep_decision_using_natural_values() -> None:
    outcome, _ = run("4d6kh3--1", [3, 6, 1, 5])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [2, 5, 0, 4]
    assert kept_flags(term) == [True, True, False, True]
    assert term.value == 11
    assert format_outcome(outcome) == "` 11 ` ⟵ [**5**, 4, 2, ~~0~~] 4d6kh3--1"


def test_v4_per_die_applies_to_dice_replaced_by_reroll_too() -> None:
    assert text_of("2d6r1++1", [1, 4, 5]) == "` 11 ` ⟵ [6, 5, ~~2~~] 2d6r1++1"


def test_v4_per_die_explosion_uses_natural_values() -> None:
    assert text_of("1d6!--1", [6, 2]) == "` 6 ` ⟵ [**5**, 1] 1d6!--1"


def test_v4_per_die_bold_is_decided_by_natural_value() -> None:
    assert text_of("1d20--2", [20]) == "` 18 ` ⟵ [**18**] 1d20--2"
    assert text_of("1d20--2", [14]) == "` 12 ` ⟵ [12] 1d20--2"


def test_v4_per_die_success_counting_compares_modified_values() -> None:
    assert text_of("3d10++2>=10", [8, 3, 10]) == "` 2 sucessos ` ⟵ [**12**, **10**, 5] 3d10++2 >= 10"


def test_v4_per_die_zero_changes_nothing() -> None:
    assert text_of("2d6++0", [6, 2]) == "` 8 ` ⟵ [**6**, 2] 2d6++0"


def test_v4_arithmetic_minus_negative_with_spaces_still_arithmetic() -> None:
    assert text_of("1d20 - -2", [14]) == "` 16 ` ⟵ [14] 1d20 - -2"


# --------------------------------------------------------------------------- #
# v4: roll — aro / daro / taro
# --------------------------------------------------------------------------- #


def test_v4_daro_example() -> None:
    assert text_of("2d6daro", [3, 3, 5, 2]) == "` 13 ` ⟵ [5, 3, 3, 2] 2d6daro"


def test_v4_aro_rolls_again_while_whole_last_batch_matches() -> None:
    outcome, rng = run("2d6aro", [4, 4, 2, 2, 1, 5])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [4, 4, 2, 2, 1, 5]
    assert term.value == 18
    assert rng.calls == [(1, 6)] * 6
    assert rng.consumed_all


def test_v4_aro_does_not_repeat_when_first_batch_differs() -> None:
    outcome, rng = run("2d6aro", [1, 2])
    assert rng.calls == [(1, 6), (1, 6)]
    assert outcome.lines[0].terms[0].value == 3
    assert format_outcome(outcome) == "` 3 ` ⟵ [2, **1**] 2d6aro"


def test_v4_aro_only_the_last_batch_decides() -> None:
    # Lote 1 (3,3) igual; lote 2 (3,5) diferente: para, mesmo que o 3 do lote 1 se repita.
    outcome, rng = run("2d6aro", [3, 3, 3, 5])
    assert dice_values(outcome.lines[0].terms[0]) == [3, 3, 3, 5]
    assert rng.consumed_all


def test_v4_taro_example() -> None:
    assert text_of("3d6taro", [2, 2, 2, 4, 4, 1]) == "` 15 ` ⟵ [4, 4, 2, 2, 2, **1**] 3d6taro"


def test_v4_taro_batch_needs_all_three_equal() -> None:
    outcome, rng = run("3d6taro", [2, 2, 3])
    assert len(rng.calls) == 3
    assert outcome.lines[0].terms[0].value == 7


def test_v4_aro_all_dice_kept_and_extra_dice_appended_in_generation_order() -> None:
    outcome, _ = run("2d6daro", [3, 3, 5, 2])
    term = outcome.lines[0].terms[0]
    assert dice_values(term) == [3, 3, 5, 2]
    assert all(kept_flags(term))


def test_v4_aro_is_capped_by_max_explosions() -> None:
    outcome, rng = run("2d6aro", [], default=3)
    term = outcome.lines[0].terms[0]
    assert len(term.dice) == 2 + MAX_EXPLOSIONS
    assert len(rng.calls) == 2 + MAX_EXPLOSIONS
    assert term.value == 3 * (2 + MAX_EXPLOSIONS)


def test_v4_taro_is_capped_by_max_explosions() -> None:
    outcome, _ = run("3d6taro", [], default=2)
    term = outcome.lines[0].terms[0]
    assert 3 <= len(term.dice) <= 3 + MAX_EXPLOSIONS
    assert (len(term.dice) - 3) % 3 == 0
    assert (len(term.dice) - 3) + 3 > MAX_EXPLOSIONS


@pytest.mark.parametrize("text", ["4d6!aro", "4d6aro!", "4d6r1aro", "4d6aror1", "4d6kh2aro"])
def test_v4_aro_cannot_be_combined_with_explosion_reroll_or_keep(text: str) -> None:
    with pytest.raises(DiceParseError):
        parse_roll(text)


# --------------------------------------------------------------------------- #
# v4: roll — Burning Wheel
# --------------------------------------------------------------------------- #


def test_v4_burning_wheel_b4_example() -> None:
    assert text_of("B4", [5, 2, 4, 1]) == "` 2 sucessos ` ⟵ [**5**, **4**, 2, 1] 4d6 >> 4"


def test_v4_burning_wheel_g3_exploding() -> None:
    assert text_of("G3!", [6, 3, 2, 4]) == "` 3 sucessos ` ⟵ [**6**, **4**, **3**, 2] 3d6! >> 3"


def test_v4_burning_wheel_w2_singular() -> None:
    assert text_of("W2", [2, 1]) == "` 1 sucesso ` ⟵ [**2**, 1] 2d6 >> 2"


def test_v4_burning_wheel_zero_successes() -> None:
    assert text_of("B2", [1, 2]) == "` 0 sucessos ` ⟵ [2, 1] 2d6 >> 4"


def test_v4_burning_wheel_repeat() -> None:
    assert text_of("2#B2", [5, 1, 2, 3]) == (
        "` 1 sucesso ` ⟵ [**5**, 1] 2d6 >> 4\n` 0 sucessos ` ⟵ [3, 2] 2d6 >> 4"
    )


def test_v4_burning_wheel_is_success_counting() -> None:
    outcome, _ = run("B4", [5, 2, 4, 1])
    line = outcome.lines[0]
    assert line.successes == 2
    assert line.total == 2
    assert line.passed is None
    assert capture_value(outcome) == 2


def test_v4_burning_wheel_with_comment() -> None:
    outcome, _ = run("B4 teste de Força", [5, 2, 4, 1])
    assert outcome.comment == "teste de Força"
    assert format_outcome(outcome).startswith("'teste de Força', ` 2 sucessos `")


def test_v4_burning_wheel_calls_rng_once_per_die() -> None:
    _, rng = run("B4", [5, 2, 4, 1])
    assert rng.calls == [(1, 6)] * 4


# --------------------------------------------------------------------------- #
# v4: regressão da sintaxe pedida pelo dono do projeto
# --------------------------------------------------------------------------- #


class TestRequestedSyntax:
    """Cada forma abaixo precisa continuar sendo rolagem (ou não ser, quando indicado)."""

    @pytest.mark.parametrize(
        ("text", "values", "expected"),
        [
            ("1d20", [14], "` 14 ` ⟵ [14] 1d20"),
            ("d20+5", [14], "` 19 ` ⟵ [14] 1d20 + 5"),
            ("2d20", [14, 20], "` 34 ` ⟵ [**20**, 14] 2d20"),
            ("2#d20", [1, 13], "` 1 ` ⟵ [**1**] 1d20\n` 13 ` ⟵ [13] 1d20"),
            ("4d6kh3", [3, 6, 1, 5], "` 14 ` ⟵ [**6**, 5, 3, ~~1~~] 4d6kh3"),
            ("2d20kl1", [20, 7], "` 7 ` ⟵ [~~20~~, 7] 2d20kl1"),
            ("4d6k3", [3, 6, 1, 5], "` 14 ` ⟵ [**6**, 5, 3, ~~1~~] 4d6kh3"),
            ("4d6dh1", [3, 6, 1, 5], "` 9 ` ⟵ [~~6~~, 5, 3, **1**] 4d6dh1"),
            ("4d6dl1", [3, 6, 1, 5], "` 14 ` ⟵ [**6**, 5, 3, ~~1~~] 4d6dl1"),
            ("1d6!", [6, 6, 2], "` 14 ` ⟵ [**6**, **6**, 2] 1d6!"),
            ("2d6r1", [1, 4, 5], "` 9 ` ⟵ [5, 4, ~~1~~] 2d6r1"),
            ("3d10>=7", [10, 3, 8], "` 2 sucessos ` ⟵ [**10**, **8**, 3] 3d10 >= 7"),
            ("3d10>7", [10, 3, 8], "` 2 sucessos ` ⟵ [**10**, **8**, 3] 3d10 > 7"),
            ("3d10<3", [10, 3, 1], "` 1 sucesso ` ⟵ [10, 3, **1**] 3d10 < 3"),
            ("3d10<=3", [10, 3, 1], "` 2 sucessos ` ⟵ [10, **3**, **1**] 3d10 <= 3"),
            ("3d10=10", [10, 3, 10], "` 2 sucessos ` ⟵ [**10**, **10**, 3] 3d10 = 10"),
            ("(2d6+4)*2", [3, 4], "` 22 ` ⟵ ([4, 3] 2d6 + 4) * 2"),
            ("1d20 ataque", [17], "'ataque', ` 17 ` ⟵ [17] 1d20"),
            ("1d20 # ataque", [17], "'ataque', ` 17 ` ⟵ [17] 1d20"),
            ("1d20#ataque", [17], "'ataque', ` 17 ` ⟵ [17] 1d20"),
            ("1d20+5 # no goblin", [14], "'no goblin', ` 19 ` ⟵ [14] 1d20 + 5"),
        ],
    )
    def test_formatted_result(self, text: str, values: list[int], expected: str) -> None:
        assert text_of(text, values) == expected

    @pytest.mark.parametrize("text", ["2+2", "10", "  2 + 2", "(3+1)*2"])
    def test_plain_math_is_not_a_roll(self, text: str) -> None:
        assert parse_roll(text) is None

    @pytest.mark.parametrize("text", ["2+2", "10"])
    def test_plain_math_is_a_roll_only_when_dice_not_required(self, text: str) -> None:
        request = parse_roll(text, require_dice=False)
        assert request is not None
        assert request.has_dice is False

    def test_comment_after_space(self) -> None:
        request = parse_roll("1d20 ataque")
        assert request is not None and request.comment == "ataque"

    def test_comment_after_hash(self) -> None:
        request = parse_roll("1d20#ataque")
        assert request is not None and request.comment == "ataque"
        request = parse_roll("1d20 # ataque")
        assert request is not None and request.comment == "ataque"


# --------------------------------------------------------------------------- #
# Aleatoriedade do gerador padrão (v4.1, ajuste 8)
# --------------------------------------------------------------------------- #


def _roll_values(text: str, times: int) -> list[int]:
    """Rola `text` `times` vezes com o gerador PADRÃO (sem `rng`) e junta os valores dos dados,
    na ordem de geração."""
    request = parse_roll(text)
    assert request is not None
    values: list[int] = []
    for _ in range(times):
        outcome = roll(request)
        for line in outcome.lines:
            for term in line.terms:
                values.extend(die.value for die in term.dice)
    return values


@pytest.fixture(scope="module")
def d20_samples() -> list[int]:
    # 100d20 x 2 000 = 200 000 dados; cada rolagem fica contígua na lista.
    return _roll_values("100d20", 2000)


@pytest.fixture(scope="module")
def d6_samples() -> list[int]:
    # 100d6 x 600 = 60 000 dados.
    return _roll_values("100d6", 600)


class TestDefaultGeneratorRandomness:
    """Testes estatísticos do gerador padrão de `roll(request)`.

    Tolerâncias a mais de 5 desvios-padrão da esperança: o teste não pode ser instável.
    """

    def test_default_generator_is_a_single_system_random_instance(self) -> None:
        import bot.domain.dice as dice_module

        generators = [
            value for value in vars(dice_module).values() if isinstance(value, random.SystemRandom)
        ]
        assert len(generators) == 1

    def test_default_generator_ignores_the_global_random_seed(self) -> None:
        # SystemRandom ignora `random.seed`: semear o módulo global não torna a rolagem repetível.
        request = parse_roll("50d20")
        assert request is not None
        random.seed(12345)
        first = [d.value for d in roll(request).lines[0].terms[0].dice]
        random.seed(12345)
        second = [d.value for d in roll(request).lines[0].terms[0].dice]
        assert first != second

    def test_samples_have_the_expected_size(
        self, d20_samples: list[int], d6_samples: list[int]
    ) -> None:
        assert len(d20_samples) == 200_000
        assert len(d6_samples) == 60_000

    def test_d20_all_faces_appear_and_stay_in_range(self, d20_samples: list[int]) -> None:
        assert set(d20_samples) == set(range(1, 21))

    def test_d20_each_face_is_between_4_5_and_5_5_percent(self, d20_samples: list[int]) -> None:
        counts = Counter(d20_samples)
        total = len(d20_samples)
        for face in range(1, 21):
            share = counts[face] / total
            assert 0.045 <= share <= 0.055, f"face {face}: {share:.4%}"

    def test_d20_mean_is_between_10_4_and_10_6(self, d20_samples: list[int]) -> None:
        mean = sum(d20_samples) / len(d20_samples)
        assert 10.4 <= mean <= 10.6, f"média {mean:.4f}"

    def test_d20_same_value_in_consecutive_dice_is_between_4_5_and_5_5_percent(
        self, d20_samples: list[int]
    ) -> None:
        # Só pares dentro da mesma rolagem de 100 dados (a fronteira entre rolagens fica fora).
        pairs = 0
        equal = 0
        for start in range(0, len(d20_samples), 100):
            block = d20_samples[start : start + 100]
            for previous, current in zip(block, block[1:]):
                pairs += 1
                equal += previous == current
        share = equal / pairs
        assert pairs == 2000 * 99
        assert 0.045 <= share <= 0.055, f"repetição consecutiva: {share:.4%}"

    def test_d6_each_face_is_between_15_7_and_17_7_percent(self, d6_samples: list[int]) -> None:
        counts = Counter(d6_samples)
        total = len(d6_samples)
        assert set(counts) == set(range(1, 7))
        for face in range(1, 7):
            share = counts[face] / total
            assert 0.157 <= share <= 0.177, f"face {face}: {share:.4%}"

    def test_two_consecutive_50d20_rolls_are_different_sequences(self) -> None:
        request = parse_roll("50d20")
        assert request is not None
        first = [d.value for d in roll(request).lines[0].terms[0].dice]
        second = [d.value for d in roll(request).lines[0].terms[0].dice]
        assert len(first) == len(second) == 50
        assert first != second
