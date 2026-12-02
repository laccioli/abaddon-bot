"""Texto do painel da ordem de jogada: markdown do Discord + blocos ```text, sem embed.

Lógica pura: nada de `discord` aqui. A saída vai inteira no `content` da mensagem.
"""

import re
from typing import Final

from bot.domain.models import (
    MAX_POI_LENGTH,
    MAX_POINTS_OF_INTEREST,
    Participant,
    Scene,
    ScenePhase,
)
from bot.domain.turn_order import current_participant, format_round

CONTENT_LIMIT: Final[int] = 2000
NAME_COLUMN: Final[int] = 27  # largura da coluna do nome
MAX_NAME_DISPLAY: Final[int] = 26  # nome exibido tem no máximo isso (sobra 1 espaço)
ROLL_COLUMN: Final[int] = 9  # "[15]" + espaços até a barra
STATE_WIDTH: Final[int] = 24  # texto do estado, dentro dos parênteses
POI_WIDTH: Final[int] = 60  # largura do ponto de interesse no modo reduzido
TURN_MARKER: Final[str] = "-> "
IDLE_MARKER: Final[str] = "   "
NO_ROLL: Final[str] = "--"
LEGEND: Final[str] = "_[] dados         //      () estado atual_"
POI_HEADER: Final[str] = "### 🔍  PONTOS DE INTERESSE:"
EMPTY_ORDER_LINE: Final[str] = "   Ninguém na ordem ainda."
TITLE: Final[str] = "### ORDEM DE JOGADA"
COLLECTING_LABEL: Final[str] = "AGUARDANDO INICIATIVA..."
COLLECTING_CALL: Final[str] = "👉 __ROLEM SEUS DADOS:__ @everyone"
NEXT_LABEL: Final[str] = "👉 __PRÓXIMO A ROLAR:__"
CLOSED_LABEL: Final[str] = "ENCERRADO ✅"
REOPENED_CALL: Final[str] = "➕ AGUARDANDO INICIATIVA..."  # entrada reaberta (v4.2)

_OPEN_FENCE: Final[str] = "```text"
_CLOSE_FENCE: Final[str] = "```"
_ELLIPSIS: Final[str] = "…"
_WHITESPACE: Final[re.Pattern[str]] = re.compile(r"\s+")
_POI_SEPARATORS: Final[re.Pattern[str]] = re.compile(r"[,\r\n]")
_NOBODY: Final[str] = "—"
# Reserva só para valores absurdos (nunca acontece com as rolagens capturadas pelo bot).
_MAX_ROLL_DISPLAY: Final[int] = ROLL_COLUMN - 2


def _shorten(text: str, width: int) -> str:
    """Corta em `width` caracteres; se passar, `width - 1` caracteres + `…`."""
    return text if len(text) <= width else text[: width - 1] + _ELLIPSIS


def sanitize_text(text: str) -> str:
    """Texto de usuário pronto para o bloco: sem crase, numa linha só, sem espaços repetidos."""
    return _WHITESPACE.sub(" ", text.replace("`", "'")).strip()


def format_roll(value: int | None) -> str:
    """`None` → `"--"`; senão com pelo menos 2 dígitos (`9` → `"09"`)."""
    return NO_ROLL if value is None else f"{value:02d}"


def _display_name(name: str) -> str:
    return _shorten(sanitize_text(name), MAX_NAME_DISPLAY)


def _row(participant: Participant, active: bool, roll_text: str) -> str:
    marker = TURN_MARKER if active else IDLE_MARKER
    name = _display_name(participant.name)
    brackets = f"[{roll_text}]"
    row = f"{marker}{name:<{NAME_COLUMN}}{brackets:<{ROLL_COLUMN}}|"
    note = sanitize_text(participant.note)
    if note:
        row += f"   ({_shorten(note.upper(), STATE_WIDTH)})"
    return row


def format_participant_row(participant: Participant, *, active: bool) -> str:
    """`{marcador}{nome:<27}{colchetes:<9}|{estado}`."""
    return _row(participant, active, format_roll(participant.initiative))


def _next_to_roll(scene: Scene) -> str:
    participant = current_participant(scene)
    if participant is None:
        return _NOBODY
    if participant.user_id is not None:
        return f"<@{participant.user_id}>"
    return f"`{_display_name(participant.name)}` (<@{scene.gm_user_id}>)"


def format_header(scene: Scene, *, closed: bool = False) -> str:
    """`{TITLE}  |   {meio}  |  {fim}` nos aspectos: coleta, rodada, entrada reaberta, encerrado."""
    collecting = scene.phase == ScenePhase.COLLECTING
    middle = COLLECTING_LABEL if collecting else format_round(scene.round_number)
    if closed:
        end = CLOSED_LABEL
    elif collecting:
        end = COLLECTING_CALL
    elif scene.phase == ScenePhase.REOPENED:
        end = REOPENED_CALL
    else:
        end = f"{NEXT_LABEL} {_next_to_roll(scene)}"
    return f"{TITLE}  |   {middle}  |  {end}"


def parse_points_of_interest(text: str) -> list[str]:
    """Separa por vírgula ou quebra de linha; limpa, descarta vazios e respeita os limites."""
    items: list[str] = []
    for part in _POI_SEPARATORS.split(text):
        cleaned = sanitize_text(part)[:MAX_POI_LENGTH].strip()
        if cleaned:
            items.append(cleaned)
        if len(items) >= MAX_POINTS_OF_INTEREST:
            break
    return items


def _base_lines(scene: Scene, *, closed: bool, clip_rolls: bool) -> list[str]:
    lines = [format_header(scene, closed=closed), _OPEN_FENCE]
    if not scene.participants:
        lines.append(EMPTY_ORDER_LINE)
    marks_turn = not closed and scene.phase != ScenePhase.COLLECTING
    for index, participant in enumerate(scene.participants):
        active = marks_turn and index == scene.turn_index
        roll_text = format_roll(participant.initiative)
        if clip_rolls:
            roll_text = _shorten(roll_text, _MAX_ROLL_DISPLAY)
        lines.append(_row(participant, active, roll_text))
    lines.extend([_CLOSE_FENCE, LEGEND])
    return lines


def _poi_lines(texts: list[str], hidden: int) -> list[str]:
    lines = [POI_HEADER, _OPEN_FENCE, *(f"-  {text}" for text in texts)]
    if hidden > 0:
        lines.append(f"{_ELLIPSIS}  e mais {hidden}")
    lines.append(_CLOSE_FENCE)
    return lines


def _join(lines: list[str]) -> str:
    return "\n".join(lines)


def render_tracker(scene: Scene, *, closed: bool = False) -> str:
    """Painel completo, sempre com até `CONTENT_LIMIT` caracteres e cercas fechadas.

    `closed=True` = painel encerrado (histórico): cabeçalho com `ENCERRADO ✅` e sem `->`.
    Se não couber, degrada só os pontos de interesse: (1) corta cada um em `POI_WIDTH`;
    (2) remove pontos do fim com a linha `…  e mais N`; (3) omite a seção.
    """
    base = _base_lines(scene, closed=closed, clip_rolls=False)
    if len(_join(base)) > CONTENT_LIMIT:
        # Fora do contrato: só com rolagens/rodadas absurdas. Encurta os colchetes.
        base = _base_lines(scene, closed=closed, clip_rolls=True)
    points = [sanitize_text(point.text) for point in scene.points_of_interest]
    points = [text for text in points if text]
    if points:
        full = _join([*base, *_poi_lines(points, 0)])
        if len(full) <= CONTENT_LIMIT:
            return full
        short = [_shorten(text, POI_WIDTH) for text in points]
        reduced = _join([*base, *_poi_lines(short, 0)])
        if len(reduced) <= CONTENT_LIMIT:
            return reduced
        for shown in range(len(short) - 1, 0, -1):
            text = _join([*base, *_poi_lines(short[:shown], len(short) - shown)])
            if len(text) <= CONTENT_LIMIT:
                return text
    text = _join(base)
    if len(text) <= CONTENT_LIMIT:
        return text
    # Último recurso (inalcançável com os limites do modelo): corta linhas do bloco,
    # mantendo as cercas fechadas.
    header, rows = base[0], base[2:-2]
    while rows:
        rows.pop()
        text = _join([header, _OPEN_FENCE, *rows, _ELLIPSIS, _CLOSE_FENCE, LEGEND])
        if len(text) <= CONTENT_LIMIT:
            return text
    return _join([header[: CONTENT_LIMIT // 2].replace("`", "'"), LEGEND])
