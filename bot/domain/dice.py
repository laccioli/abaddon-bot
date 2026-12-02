"""Motor de dados no estilo Rollem (https://rollem.rocks/docs/syntax).

Suporta repetição `N#`, aritmética com parênteses, keep/drop, explosão, reroll, contagem
de sucessos, comparação de total e comentários; na v4, critrange `c`, `++`/`--` por dado,
`aro`/`daro`/`taro` e Burning Wheel (`B4`, `G3!`, `W2`). Parser descendente recursivo
escrito à mão.

Lógica pura: nada de `discord` aqui. O gerador é usado **somente** por `rng.randint(a, b)`,
para que os testes possam passar um objeto falso com valores roteirizados.
"""

import math
import operator
import random
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Final

from pydantic import BaseModel

MAX_DICE: Final[int] = 100  # dados por termo
MIN_SIDES: Final[int] = 2
MAX_SIDES: Final[int] = 1000
MAX_REPEAT: Final[int] = 20  # N em N#expr
MAX_TOTAL_DICE: Final[int] = 500  # soma dos dados de todos os termos × repetições
MAX_NUMBER: Final[int] = 1_000_000  # maior literal numérico
MAX_DEPTH: Final[int] = 20  # parênteses aninhados
MAX_EXPLOSIONS: Final[int] = 100  # dados extras por termo
MAX_REROLLS: Final[int] = 100  # rerolls por dado
MAX_COMMENT_LENGTH: Final[int] = 100
MESSAGE_LIMIT: Final[int] = 2000
ARROW: Final[str] = "⟵"  # U+27F5

_SYSTEM_RNG: Final[random.Random] = random.SystemRandom()
_ELLIPSIS: Final[str] = "…"
_WS: Final[str] = " \t"
_DIGITS: Final[str] = "0123456789"
# Números com mais dígitos que isto viram um valor sentinela (já fora de qualquer limite),
# para nunca converter strings gigantes com `int()`.
_MAX_DIGITS: Final[int] = 30
_HUGE: Final[int] = 10**_MAX_DIGITS
# Teto duro de aninhamento do parser (proteção contra estouro de recursão). Acima de
# `MAX_DEPTH` a mensagem já é recusada; este teto só decide até onde a sintaxe é lida.
_PARSE_DEPTH_CAP: Final[int] = 50
_MAX_RESULT_BITS: Final[int] = 10_000

_COMPARISONS: Final[tuple[str, ...]] = (">=", "<=", ">>", "<<", "==", ">", "<", "=")
_REROLL_OPS: Final[tuple[str, ...]] = ("<=", ">=", "<", ">", "=")
_KEEP_DROP: Final[tuple[str, ...]] = ("kh", "kl", "dh", "dl", "k", "d")
_KEEP_ALIASES: Final[dict[str, str]] = {"k": "kh", "d": "dl"}
# "and roll over": `daro` e `taro` antes de `aro` (prefixo mais longo).
_ARO_TOKENS: Final[tuple[str, ...]] = ("daro", "taro", "aro")
# Burning Wheel: letra MAIÚSCULA → limiar de sucesso (`BX` ≡ `Xd6 >> 4`).
_BURNING_WHEEL: Final[dict[str, int]] = {"B": 4, "G": 3, "W": 2}

_COMPARE_FUNCS: Final[dict[str, Callable[[float, float], bool]]] = {
    ">=": operator.ge,
    "<=": operator.le,
    ">>": operator.ge,
    "<<": operator.le,
    "=": operator.eq,
    ">": operator.gt,
    "<": operator.lt,
}
_FATE_SYMBOLS: Final[dict[int, str]] = {1: "+", 0: "0", -1: "-"}


class DiceParseError(ValueError):
    """Expressão de dados inválida (mensagem em PT-BR, em uma linha, pronta para exibir)."""


# --------------------------------------------------------------------------- árvore interna


@dataclass(frozen=True, slots=True)
class _Number:
    value: int | float
    text: str  # forma canônica


@dataclass(frozen=True, slots=True)
class _Reroll:
    once: bool
    op: str  # "=", "<", ">", "<=", ">="
    value: int

    def matches(self, value: int) -> bool:
        return _COMPARE_FUNCS[self.op](value, self.value)

    def notation(self) -> str:
        op = "" if self.op == "=" else self.op
        return f"r{'o' if self.once else ''}{op}{self.value}"


@dataclass(frozen=True, slots=True)
class _Dice:
    count: int
    sides: int  # Fate: 3 (faces -1, 0, 1)
    fate: bool
    explode: bool
    explode_at: int | None
    reroll: _Reroll | None
    keep: tuple[str, int] | None  # ("kh" | "kl" | "dh" | "dl", N)
    no_sort: bool
    duplicated: str | None  # tipo de modificador repetido (erro de limite)
    aro: str | None = None  # "aro" | "daro" | "taro" (Tunnels & Trolls)
    crit: int | None = None  # critrange `cZ`
    per_die: tuple[str, int] | None = None  # ("++" | "--", N): aplicado a cada dado

    @property
    def shift(self) -> int:
        """Quanto somar ao valor natural de cada dado (`++N` → `+N`, `--N` → `-N`)."""
        if self.per_die is None:
            return 0
        op, amount = self.per_die
        return amount if op == "++" else -amount

    def notation(self) -> str:
        # Ordem canônica: explosão, reroll, keep/drop, aro, critrange, por dado, ns.
        text = f"{self.count}d{'F' if self.fate else self.sides}"
        if self.explode:
            text += "!" if self.explode_at is None else f"!{self.explode_at}"
        if self.reroll is not None:
            text += self.reroll.notation()
        if self.keep is not None:
            text += f"{self.keep[0]}{self.keep[1]}"
        if self.aro is not None:
            text += self.aro
        if self.crit is not None:
            text += f"c{self.crit}"
        if self.per_die is not None:
            text += f"{self.per_die[0]}{self.per_die[1]}"
        if self.no_sort:
            text += "ns"
        return text


@dataclass(frozen=True, slots=True)
class _Neg:
    count: int  # quantidade de sinais de menos colados
    operand: "_Node"


@dataclass(frozen=True, slots=True)
class _Paren:
    inner: "_Node"


@dataclass(frozen=True, slots=True)
class _Chain:
    """Sequência associativa à esquerda (`a + b - c` ou `a * b / c`), sem recursão profunda."""

    first: "_Node"
    rest: tuple[tuple[str, "_Node"], ...]


_Node = _Number | _Dice | _Neg | _Paren | _Chain


@dataclass(frozen=True, slots=True)
class _Expr:
    left: _Node
    cmp: str | None = None  # canônico ("==" vira "=")
    right: _Node | None = None


class _TooDeep(Exception):
    """Aninhamento acima do teto duro do parser."""


# --------------------------------------------------------------------------- modelos públicos


@dataclass(frozen=True, slots=True)
class RollRequest:
    """Pedido de rolagem já validado. Imutável; a árvore interna é privada."""

    repeat: int  # 1 quando não há `N#`
    comment: str  # "" quando não há
    has_dice: bool  # a expressão tem pelo menos um termo de dados
    forced: bool  # mensagem começou com `&`
    expression: str  # forma canônica, sem resultados
    _tree: _Expr = field(repr=False, compare=False)


class DieResult(BaseModel, frozen=True):
    value: int  # dado Fate: -1, 0 ou 1
    kept: bool = True  # False = descartado por keep/drop ou substituído por reroll
    highlighted: bool = False  # sai em negrito


class DiceTermResult(BaseModel, frozen=True):
    notation: str  # canônica, ex.: "4d6kh3"
    dice: tuple[DieResult, ...]  # na ordem de geração
    value: int  # soma dos mantidos, ou nº de sucessos (contagem)


class RollLine(BaseModel, frozen=True):
    total: int | float
    expression: str  # canônica, sem resultados
    breakdown: str  # canônica com os resultados, ex.: "[**20**, 14] 2d20"
    terms: tuple[DiceTermResult, ...]  # na ordem em que aparecem na expressão
    successes: int | None = None  # preenchido na contagem de sucessos
    passed: bool | None = None  # preenchido na comparação de total


class RollOutcome(BaseModel, frozen=True):
    lines: tuple[RollLine, ...]  # uma por repetição
    comment: str = ""
    has_dice: bool = True


# --------------------------------------------------------------------------- parser


def _fold_case(text: str) -> str:
    """Minúsculas caractere a caractere, preservando o comprimento (posições batem)."""
    return "".join(
        lowered if len(lowered := char.lower()) == 1 else char for char in text
    )


def _int_value(digits: str) -> int:
    stripped = digits.lstrip("0") or "0"
    if len(stripped) > _MAX_DIGITS:
        return _HUGE
    return int(stripped)


class _Parser:
    def __init__(self, text: str) -> None:
        self.text = _fold_case(text)
        self.size = len(self.text)
        self.pos = 0
        self.max_depth = 0

    # ------------------------------------------------------------------ utilitários

    def peek(self, offset: int = 0) -> str:
        index = self.pos + offset
        return self.text[index] if index < self.size else ""

    def startswith(self, token: str) -> bool:
        return self.text.startswith(token, self.pos)

    def skip_ws(self) -> None:
        while self.pos < self.size and self.text[self.pos] in _WS:
            self.pos += 1

    def digits(self) -> str | None:
        start = self.pos
        while self.pos < self.size and self.text[self.pos] in _DIGITS:
            self.pos += 1
        return self.text[start : self.pos] if self.pos > start else None

    # ------------------------------------------------------------------ gramática

    def expr(self) -> _Expr | None:
        left = self.sum(0)
        if left is None:
            return None
        save = self.pos
        self.skip_ws()
        for token in _COMPARISONS:
            if self.startswith(token):
                self.pos += len(token)
                self.skip_ws()
                right = self.sum(0)
                if right is not None:
                    return _Expr(left, "=" if token == "==" else token, right)
                break
        self.pos = save
        return _Expr(left)

    def sum(self, depth: int) -> _Node | None:
        return self._chain(depth, "+-", self.product)

    def product(self, depth: int) -> _Node | None:
        return self._chain(depth, "*/", self.unary)

    def _chain(
        self, depth: int, operators: str, operand: Callable[[int], _Node | None]
    ) -> _Node | None:
        first = operand(depth)
        if first is None:
            return None
        rest: list[tuple[str, _Node]] = []
        while True:
            save = self.pos
            self.skip_ws()
            op = self.peek()
            if op and op in operators:
                self.pos += 1
                self.skip_ws()
                right = operand(depth)
                if right is not None:
                    rest.append((op, right))
                    continue
            self.pos = save
            break
        return first if not rest else _Chain(first, tuple(rest))

    def unary(self, depth: int) -> _Node | None:
        save = self.pos
        count = 0
        while self.peek() == "-":
            self.pos += 1
            count += 1
        atom = self.atom(depth)
        if atom is None:
            self.pos = save
            return None
        return atom if count == 0 else _Neg(count, atom)

    def atom(self, depth: int) -> _Node | None:
        if self.peek() == "(":
            return self.paren(depth)
        dice = self.dice()
        if dice is not None:
            return dice
        return self.number()

    def paren(self, depth: int) -> _Node | None:
        save = self.pos
        inner_depth = depth + 1
        if inner_depth > _PARSE_DEPTH_CAP:
            raise _TooDeep
        self.pos += 1
        self.skip_ws()
        inner = self.sum(inner_depth)
        if inner is not None:
            self.skip_ws()
            if self.peek() == ")":
                self.pos += 1
                self.max_depth = max(self.max_depth, inner_depth)
                return _Paren(inner)
        self.pos = save
        return None

    def number(self) -> _Number | None:
        whole = self.digits()
        if whole is None:
            return None
        following = self.peek(1)
        if self.peek() == "." and following and following in _DIGITS:
            self.pos += 1
            fraction = self.digits() or "0"
            integer_text = whole.lstrip("0") or "0"
            if len(integer_text) > _MAX_DIGITS:
                return _Number(float(_HUGE), f"{_HUGE}.{fraction}")
            text = f"{integer_text}.{fraction}"
            return _Number(float(text), text)
        value = _int_value(whole)
        return _Number(value, str(value))

    def dice(self) -> _Dice | None:
        save = self.pos
        count_text = self.digits()
        if self.peek() != "d":
            self.pos = save
            return None
        self.pos += 1
        fate = False
        sides_text = self.digits()
        if sides_text is not None:
            sides = _int_value(sides_text)
        elif self.peek() == "%":
            self.pos += 1
            sides = 100
        elif self.peek() == "f":
            self.pos += 1
            sides = 3
            fate = True
        else:
            self.pos = save
            return None
        count = 1 if count_text is None else _int_value(count_text)

        explode = False
        explode_at: int | None = None
        reroll: _Reroll | None = None
        keep: tuple[str, int] | None = None
        no_sort = False
        aro: str | None = None
        crit: int | None = None
        per_die: tuple[str, int] | None = None
        seen: set[str] = set()
        duplicated: str | None = None

        def mark(kind: str) -> None:
            nonlocal duplicated
            if kind in seen and duplicated is None:
                duplicated = kind
            seen.add(kind)

        while True:
            char = self.peek()
            # `++N` / `--N` (por dado) vem antes do operador binário: `1d20--2` é por dado.
            if self.startswith("++") or self.startswith("--"):
                save_mod = self.pos
                op = self.text[self.pos : self.pos + 2]
                self.pos += 2
                amount = self.digits()
                if amount is None:
                    self.pos = save_mod
                    break
                mark("soma/subtração por dado")
                per_die = (op, _int_value(amount))
                continue
            if char == "c":
                save_mod = self.pos
                self.pos += 1
                threshold = self.digits()
                if threshold is None:
                    self.pos = save_mod
                    break
                mark("critrange")
                crit = _int_value(threshold)
                continue
            aro_token = next(
                (token for token in _ARO_TOKENS if self.startswith(token)), None
            )
            if aro_token is not None:
                self.pos += len(aro_token)
                mark("aro")
                aro = aro_token
                continue
            if char == "!":
                self.pos += 1
                threshold = self.digits()
                mark("explosão")
                explode = True
                explode_at = None if threshold is None else _int_value(threshold)
                continue
            if char == "r":
                self.pos += 1
                once = False
                if self.peek() == "o":
                    self.pos += 1
                    once = True
                reroll = self._reroll_condition(once)
                mark("reroll")
                continue
            if char == "n" and self.peek(1) == "s":
                self.pos += 2
                mark("ns")
                no_sort = True
                continue
            parsed_keep = self._keep_drop()
            if parsed_keep is not None:
                mark("keep/drop")
                keep = parsed_keep
                continue
            break

        return _Dice(
            count=count,
            sides=sides,
            fate=fate,
            explode=explode,
            explode_at=explode_at,
            reroll=reroll,
            keep=keep,
            no_sort=no_sort,
            duplicated=duplicated,
            aro=aro,
            crit=crit,
            per_die=per_die,
        )

    def _reroll_condition(self, once: bool) -> _Reroll:
        save = self.pos
        for op in _REROLL_OPS:
            if self.startswith(op):
                self.pos += len(op)
                value = self.digits()
                if value is not None:
                    return _Reroll(once, op, _int_value(value))
                self.pos = save
                return _Reroll(once, "=", 1)
        value = self.digits()
        if value is not None:
            return _Reroll(once, "=", _int_value(value))
        return _Reroll(once, "=", 1)

    def _keep_drop(self) -> tuple[str, int] | None:
        for token in _KEEP_DROP:
            if self.startswith(token):
                save = self.pos
                self.pos += len(token)
                value = self.digits()
                if value is not None:
                    return (_KEEP_ALIASES.get(token, token), _int_value(value))
                self.pos = save
        return None


# --------------------------------------------------------------------------- forma canônica e análise


def _render(node: _Node) -> str:
    match node:
        case _Number():
            return node.text
        case _Dice():
            return node.notation()
        case _Neg():
            return "-" * node.count + _render(node.operand)
        case _Paren():
            return f"({_render(node.inner)})"
        case _Chain():
            text = _render(node.first)
            for op, operand in node.rest:
                text += f" {op} {_render(operand)}"
            return text


def _render_expr(expr: _Expr) -> str:
    text = _render(expr.left)
    if expr.cmp is not None and expr.right is not None:
        text += f" {expr.cmp} {_render(expr.right)}"
    return text


def _walk(node: _Node) -> list[_Node]:
    """Todos os nós (pré-ordem). A profundidade é limitada pelo teto do parser."""
    nodes: list[_Node] = [node]
    match node:
        case _Neg():
            nodes.extend(_walk(node.operand))
        case _Paren():
            nodes.extend(_walk(node.inner))
        case _Chain():
            nodes.extend(_walk(node.first))
            for _, operand in node.rest:
                nodes.extend(_walk(operand))
        case _:
            pass
    return nodes


def _expr_nodes(expr: _Expr) -> list[_Node]:
    nodes = _walk(expr.left)
    if expr.right is not None:
        nodes.extend(_walk(expr.right))
    return nodes


def _validate_dice(node: _Dice) -> None:
    notation = node.notation() if node.count <= MAX_DICE and node.sides <= MAX_SIDES else None
    where = f" (em `{notation}`)" if notation else ""
    if not 1 <= node.count <= MAX_DICE:
        raise DiceParseError(f"A quantidade de dados por termo deve ficar entre 1 e {MAX_DICE}.")
    if not node.fate and not MIN_SIDES <= node.sides <= MAX_SIDES:
        raise DiceParseError(
            f"O número de faces deve ficar entre {MIN_SIDES} e {MAX_SIDES}."
        )
    if node.duplicated is not None:
        raise DiceParseError(
            f"O modificador de {node.duplicated} aparece mais de uma vez no mesmo termo{where}."
        )
    if node.fate and (
        node.explode
        or node.reroll is not None
        or node.aro is not None
        or node.crit is not None
        or node.per_die is not None
    ):
        raise DiceParseError(
            f"Dado Fate não aceita explosão, reroll, critrange, `++`/`--` nem `aro`{where}."
        )
    if node.per_die is not None and node.per_die[1] > MAX_NUMBER:
        limit = f"{MAX_NUMBER:,}".replace(",", ".")
        raise DiceParseError(f"Números maiores que {limit} não são aceitos.")
    if node.crit is not None:
        if node.keep is not None:
            raise DiceParseError(f"Critrange (`c`) não combina com keep/drop no mesmo termo{where}.")
        if not 2 <= node.crit <= node.sides:
            raise DiceParseError(f"O critrange deve ficar entre 2 e {node.sides}{where}.")
    if node.aro is not None:
        if node.explode or node.reroll is not None or node.keep is not None:
            raise DiceParseError(
                f"`{node.aro}` não combina com explosão, reroll nem keep/drop{where}."
            )
        if node.aro == "aro" and node.count < 2:
            raise DiceParseError(f"`aro` precisa de pelo menos 2 dados{where}.")
        if node.aro == "daro" and node.count != 2:
            raise DiceParseError(f"`daro` precisa de exatamente 2 dados{where}.")
        if node.aro == "taro" and node.count != 3:
            raise DiceParseError(f"`taro` precisa de exatamente 3 dados{where}.")
    if node.explode and node.explode_at is not None and not 2 <= node.explode_at <= node.sides:
        raise DiceParseError(
            f"O limiar de explosão deve ficar entre 2 e {node.sides}{where}."
        )
    reroll = node.reroll
    if reroll is not None and all(reroll.matches(face) for face in range(1, node.sides + 1)):
        raise DiceParseError(f"Esse reroll pega todas as faces e nunca terminaria{where}.")


def _validate(expr: _Expr, repeat: int, depth: int) -> None:
    if not 1 <= repeat <= MAX_REPEAT:
        raise DiceParseError(f"A repetição (`N#`) deve ficar entre 1 e {MAX_REPEAT}.")
    if depth > MAX_DEPTH:
        raise DiceParseError(f"No máximo {MAX_DEPTH} níveis de parênteses aninhados.")
    total_dice = 0
    for node in _expr_nodes(expr):
        if isinstance(node, _Number) and node.value > MAX_NUMBER:
            limit = f"{MAX_NUMBER:,}".replace(",", ".")
            raise DiceParseError(f"Números maiores que {limit} não são aceitos.")
        if isinstance(node, _Dice):
            _validate_dice(node)
            total_dice += node.count
    if total_dice * repeat > MAX_TOTAL_DICE:
        raise DiceParseError(
            f"No máximo {MAX_TOTAL_DICE} dados por mensagem, somando todos os termos e repetições."
        )
    if expr.cmp in (">>", "<<") and not isinstance(expr.left, _Dice):
        raise DiceParseError(
            f"`{expr.cmp}` só funciona com um único termo de dados à esquerda (ex.: `10d6>>4`)."
        )


def _clean_comment(rest: str) -> str:
    index = 0
    while index < len(rest) and (rest[index] == "#" or rest[index].isspace()):
        index += 1
    comment = " ".join(rest[index:].split()).replace("`", "'")
    if len(comment) > MAX_COMMENT_LENGTH:
        comment = comment[: MAX_COMMENT_LENGTH - 1] + _ELLIPSIS
    return comment


def _burning_wheel(text: str, pos: int) -> tuple[_Expr, int] | None:
    """`BX`, `GX`, `WX` (com `!` opcional) a partir de `pos`, no texto ORIGINAL (maiúscula).

    Devolve a árvore expandida (`Xd6 >> limiar`, ou `Xd6! >> limiar`) e a posição do fim.
    """
    if pos >= len(text) or text[pos] not in _BURNING_WHEEL:
        return None
    end = pos + 1
    while end < len(text) and text[end] in _DIGITS:
        end += 1
    if end == pos + 1:
        return None
    count = _int_value(text[pos + 1 : end])
    explode = end < len(text) and text[end] == "!"
    if explode:
        end += 1
    threshold = _BURNING_WHEEL[text[pos]]
    dice = _Dice(
        count=count,
        sides=6,
        fate=False,
        explode=explode,
        explode_at=None,
        reroll=None,
        keep=None,
        no_sort=False,
        duplicated=None,
    )
    return _Expr(dice, ">>", _Number(threshold, str(threshold))), end


def parse_roll(text: str, *, require_dice: bool = True) -> RollRequest | None:
    """Interpreta uma mensagem como rolagem.

    `None` = não é rolagem (o bot fica calado). `DiceParseError` = é rolagem, mas fora dos
    limites (o bot responde com o erro).
    """
    parser = _Parser(text)
    forced = False
    try:
        parser.skip_ws()
        if parser.peek() == "&":
            parser.pos += 1
            forced = True
            parser.skip_ws()
        repeat = 1
        save = parser.pos
        repeat_text = parser.digits()
        if repeat_text is not None and parser.peek() == "#":
            parser.pos += 1
            repeat = _int_value(repeat_text)
            parser.skip_ws()
        else:
            parser.pos = save
        burning_wheel = _burning_wheel(text, parser.pos)
        if burning_wheel is not None:
            # Burning Wheel só vale como a expressão inteira (`B4+1`, `B4>=2` → não é rolagem).
            expr, parser.pos = burning_wheel
        else:
            expr = parser.expr()
    except _TooDeep:
        # Aninhamento muito acima do limite: decide sem ler a sintaxe inteira.
        if forced or not require_dice or "d" in _fold_case(text):
            raise DiceParseError(
                f"No máximo {MAX_DEPTH} níveis de parênteses aninhados."
            ) from None
        return None
    if expr is None:
        return None
    rest = text[parser.pos :]
    if rest and not (rest[0].isspace() or rest[0] == "#"):
        return None

    has_dice = any(isinstance(node, _Dice) for node in _expr_nodes(expr))
    if not has_dice and not forced and require_dice:
        return None

    _validate(expr, repeat, parser.max_depth)
    return RollRequest(
        repeat=repeat,
        comment=_clean_comment(rest),
        has_dice=has_dice,
        forced=forced,
        expression=_render_expr(expr),
        _tree=expr,
    )


# --------------------------------------------------------------------------- avaliação


@dataclass(slots=True)
class _Die:
    value: int
    kept: bool = True


def _apply(op: str, left: int | float, right: int | float) -> int | float:
    match op:
        case "+":
            return left + right
        case "-":
            return left - right
        case "*":
            return left * right
        case _:
            if right == 0:
                raise DiceParseError("Divisão por zero.")
            if isinstance(left, int) and isinstance(right, int) and left % right == 0:
                return left // right
            return left / right


def _check_magnitude(value: int | float) -> None:
    if isinstance(value, float) and not math.isfinite(value):
        raise DiceParseError("O resultado ficou grande demais.")
    if isinstance(value, int) and value.bit_length() > _MAX_RESULT_BITS:
        raise DiceParseError("O resultado ficou grande demais.")


class _Evaluator:
    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        self.terms: list[DiceTermResult] = []

    def roll_term(self, node: _Dice) -> list[_Die]:
        low, high = (-1, 1) if node.fate else (1, node.sides)
        dice = [_Die(self.rng.randint(low, high)) for _ in range(node.count)]
        if node.aro is not None:
            # "And roll over": enquanto o último lote saiu todo igual, rola mais um lote.
            batch = dice
            extras = 0
            while (
                len({die.value for die in batch}) == 1
                and extras + node.count <= MAX_EXPLOSIONS
            ):
                batch = [_Die(self.rng.randint(low, high)) for _ in range(node.count)]
                dice.extend(batch)
                extras += node.count
            return dice
        reroll = node.reroll
        if reroll is not None:
            limit = 1 if reroll.once else MAX_REROLLS
            for index in range(node.count):
                current = index
                rerolls = 0
                while rerolls < limit and reroll.matches(dice[current].value):
                    dice[current].kept = False
                    dice.append(_Die(self.rng.randint(low, high)))
                    current = len(dice) - 1
                    rerolls += 1
        if node.explode:
            threshold = node.sides if node.explode_at is None else node.explode_at
            extras = 0
            index = 0
            while index < len(dice) and extras < MAX_EXPLOSIONS:
                die = dice[index]
                if die.kept and die.value >= threshold:
                    dice.append(_Die(self.rng.randint(low, high)))
                    extras += 1
                index += 1
        if node.keep is not None:
            _apply_keep(dice, *node.keep)
        return dice

    @staticmethod
    def finish(
        node: _Dice, dice: list[_Die], success: Callable[[int], bool] | None
    ) -> tuple[DiceTermResult, str]:
        # Reroll, explosão e keep/drop já foram decididos com os valores naturais; aqui entra
        # o `++N`/`--N` (todos os dados, inclusive os riscados). Negrito pelo natural;
        # contagem de sucessos pelo valor já modificado.
        shift = node.shift
        results: list[DieResult] = []
        for die in dice:
            natural = die.value
            value = natural + shift
            if success is not None:
                highlighted = die.kept and success(value)
            elif node.crit is not None:
                highlighted = die.kept and (natural >= node.crit or natural == 1)
            else:
                highlighted = die.kept and not node.fate and natural in (1, node.sides)
            results.append(DieResult(value=value, kept=die.kept, highlighted=highlighted))
        if success is not None:
            value = sum(1 for die in results if die.kept and success(die.value))
        else:
            value = sum(die.value for die in results if die.kept)
        notation = node.notation()
        term = DiceTermResult(notation=notation, dice=tuple(results), value=value)
        return term, f"[{_format_dice(term.dice, node)}] {notation}"

    def evaluate(self, node: _Node) -> tuple[int | float, str]:
        match node:
            case _Number():
                return node.value, node.text
            case _Dice():
                term, text = self.finish(node, self.roll_term(node), None)
                self.terms.append(term)
                return term.value, text
            case _Neg():
                value, text = self.evaluate(node.operand)
                return (-value if node.count % 2 else value), "-" * node.count + text
            case _Paren():
                value, text = self.evaluate(node.inner)
                return value, f"({text})"
            case _Chain():
                value, text = self.evaluate(node.first)
                for op, operand in node.rest:
                    right, right_text = self.evaluate(operand)
                    value = _apply(op, value, right)
                    _check_magnitude(value)
                    text += f" {op} {right_text}"
                return value, text

    def line(self, expr: _Expr, expression: str) -> RollLine:
        self.terms = []
        if expr.cmp is None or expr.right is None:
            total, breakdown = self.evaluate(expr.left)
            _check_magnitude(total)
            return RollLine(
                total=total, expression=expression, breakdown=breakdown, terms=tuple(self.terms)
            )
        compare = _COMPARE_FUNCS[expr.cmp]
        if isinstance(expr.left, _Dice):
            # Contagem de sucessos: rola o termo, avalia a direita e só então conta.
            left = expr.left
            dice = self.roll_term(left)
            position = len(self.terms)
            right, right_text = self.evaluate(expr.right)
            _check_magnitude(right)
            term, left_text = self.finish(left, dice, lambda value: compare(value, right))
            self.terms.insert(position, term)
            return RollLine(
                total=term.value,
                expression=expression,
                breakdown=f"{left_text} {expr.cmp} {right_text}",
                terms=tuple(self.terms),
                successes=term.value,
            )
        total, left_text = self.evaluate(expr.left)
        right, right_text = self.evaluate(expr.right)
        _check_magnitude(total)
        _check_magnitude(right)
        return RollLine(
            total=total,
            expression=expression,
            breakdown=f"{left_text} {expr.cmp} {right_text}",
            terms=tuple(self.terms),
            passed=compare(total, right),
        )


def _apply_keep(dice: list[_Die], kind: str, amount: int) -> None:
    """Marca como descartados os dados que o keep/drop tira (empate: sai o gerado por último)."""
    active = [(index, die) for index, die in enumerate(dice) if die.kept]
    size = len(active)
    amount = min(amount, size)
    match kind:
        case "kh":
            drop, lowest = size - amount, True
        case "kl":
            drop, lowest = size - amount, False
        case "dh":
            drop, lowest = amount, False
        case _:  # "dl"
            drop, lowest = amount, True
    if drop <= 0:
        return
    if lowest:
        ordered = sorted(active, key=lambda item: (item[1].value, -item[0]))
    else:
        ordered = sorted(active, key=lambda item: (-item[1].value, -item[0]))
    for _, die in ordered[:drop]:
        die.kept = False


def _format_die(die: DieResult, fate: bool) -> str:
    text = _FATE_SYMBOLS.get(die.value, str(die.value)) if fate else str(die.value)
    if not die.kept:
        return f"~~{text}~~"
    if die.highlighted:
        return f"**{text}**"
    return text


def _format_dice(dice: tuple[DieResult, ...], node: _Dice) -> str:
    shown = list(dice) if node.no_sort else sorted(dice, key=lambda die: -die.value)
    return ", ".join(_format_die(die, node.fate) for die in shown)


def roll(request: RollRequest, rng: random.Random | None = None) -> RollOutcome:
    """Avalia o pedido; uma `RollLine` por repetição. Divisão por zero → `DiceParseError`."""
    evaluator = _Evaluator(_SYSTEM_RNG if rng is None else rng)
    try:
        lines = tuple(
            evaluator.line(request._tree, request.expression) for _ in range(request.repeat)
        )
    except (OverflowError, ZeroDivisionError) as error:
        raise DiceParseError("O resultado ficou grande demais ou inválido.") from error
    return RollOutcome(lines=lines, comment=request.comment, has_dice=request.has_dice)


# --------------------------------------------------------------------------- formatação


def format_number(value: int | float) -> str:
    """Inteiro → `str`; float inteiro sem casas; demais com até 2 casas, sem zeros à direita."""
    if isinstance(value, int):
        return str(value)
    if value.is_integer():
        return str(int(value))
    text = f"{round(value, 2):.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def format_line(line: RollLine) -> str:
    if line.successes is not None:
        label = "1 sucesso" if line.successes == 1 else f"{line.successes} sucessos"
        return f"` {label} ` {ARROW} {line.breakdown}"
    text = f"` {format_number(line.total)} ` {ARROW} {line.breakdown}"
    if line.passed is not None:
        text += " → **Sucesso!**" if line.passed else " → **Falha!**"
    return text


def _compose(outcome: RollOutcome, lines: list[str]) -> str:
    if len(lines) == 1 and len(outcome.lines) == 1:
        if outcome.comment:
            return f"'{outcome.comment}', {lines[0]}"
        return lines[0]
    header = [f"'{outcome.comment}'"] if outcome.comment else []
    return "\n".join([*header, *lines])


def format_outcome(outcome: RollOutcome, *, limit: int = MESSAGE_LIMIT) -> str:
    """Texto da resposta; sempre com no máximo `limit` caracteres."""
    full = [format_line(line) for line in outcome.lines]
    text = _compose(outcome, full)
    if len(text) <= limit:
        return text
    compact = [
        format_line(line.model_copy(update={"breakdown": line.expression}))
        for line in outcome.lines
    ]
    text = _compose(outcome, compact)
    if len(text) <= limit:
        return text
    header = [f"'{outcome.comment}'"] if outcome.comment else []
    kept = list(compact)
    while kept:
        kept.pop()
        text = "\n".join([*header, *kept, _ELLIPSIS])
        if len(text) <= limit:
            return text
    text = "\n".join([*header, _ELLIPSIS])
    if len(text) <= limit:
        return text
    return text[: max(limit - 1, 0)] + _ELLIPSIS if limit > 0 else ""


def capture_value(outcome: RollOutcome) -> int | None:
    """Número que vai para o painel: `None` sem dados; senão o da última linha."""
    if not outcome.has_dice or not outcome.lines:
        return None
    last = outcome.lines[-1]
    if last.successes is not None:
        return last.successes
    return math.floor(last.total)
