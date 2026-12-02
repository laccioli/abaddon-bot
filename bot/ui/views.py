"""View persistente do painel (oito botões cinza, só com emoji) e as views/modais auxiliares:
estado, pontos de interesse, NPC, escolha de personagem na coleta, `/desvincular`,
`/principal` e `/editar` (v4.3).

Regra de concorrência: toda mutação da ordem roda dentro de
`service.coordinator.lock(channel_id)`: carregar → alterar → salvar → atualizar o painel.

Mensagens efêmeras (v4.1): o Discord não as apaga sozinho, então o bot apaga cada uma em
segundo plano depois de `EPHEMERAL_TTL` (avisos, erros, confirmações) ou `LIST_TTL` (`/listar`
e mensagens com select). Ações de botão que deram certo não têm confirmação: o efeito já
aparece no painel.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable, Coroutine
from typing import TYPE_CHECKING, Any, Final

import discord

from bot.domain.dice import DiceParseError, capture_value, parse_roll, roll
from bot.domain.models import (
    MAX_NAME_LENGTH,
    MAX_NOTE_LENGTH,
    MAX_PARTICIPANTS,
    Character,
    GameTable,
    Participant,
    PointOfInterest,
    Scene,
    ScenePhase,
)
from bot.domain.tracker_layout import format_roll, parse_points_of_interest
from bot.domain.turn_order import (
    add_npc,
    back_turn,
    join_character,
    pass_turn,
    reopen_collection,
    start_round,
    turn_roller_id,
)

if TYPE_CHECKING:
    from bot.repositories.base import CharacterRepository
    from bot.ui.tracker import SceneService

log = logging.getLogger(__name__)

START_ID: Final[str] = "rpg:tracker:start"
NEXT_ID: Final[str] = "rpg:tracker:next"
PREV_ID: Final[str] = "rpg:tracker:prev"
NPC_ID: Final[str] = "rpg:tracker:npc"
STATE_ID: Final[str] = "rpg:tracker:state"
POI_ID: Final[str] = "rpg:tracker:poi"
REOPEN_ID: Final[str] = "rpg:tracker:reopen"  # v4.2: reabre a entrada (quem chegou depois)
END_ID: Final[str] = "rpg:tracker:end"
TRACKER_BUTTONS: Final[tuple[tuple[str, str], ...]] = (  # (emoji, custom_id), na ordem do painel
    ("⏪", PREV_ID),  # linha 0: play no meio
    ("▶️", START_ID),
    ("⏩", NEXT_ID),
    ("👤", NPC_ID),  # linha 1
    ("🩸", STATE_ID),
    ("🔎", POI_ID),
    ("➕", REOPEN_ID),
    ("❌", END_ID),
)
TRACKER_CUSTOM_IDS: Final[frozenset[str]] = frozenset(
    custom_id for _, custom_id in TRACKER_BUTTONS
)
# Reconhecimento do painel pelo sticky: os oito ids atuais + os da v3 e da v2 (painéis
# antigos que ainda estejam no chat logo depois da atualização não contam como mensagem).
_LEGACY_CUSTOM_IDS: Final[frozenset[str]] = frozenset(
    {
        "rpg:tracker:back_turn",  # v3
        "rpg:tracker:pass_turn",  # v3
        "rpg:tracker:roll_initiative",  # v2
        "rpg:tracker:start_round",  # v2
        "rpg:tracker:note",  # v2
    }
)
TRACKER_RECOGNITION_IDS: Final[frozenset[str]] = TRACKER_CUSTOM_IDS | _LEGACY_CUSTOM_IDS

EPHEMERAL_TTL: Final[float] = 8.0  # avisos, erros e confirmações efêmeras somem depois disso
LIST_TTL: Final[float] = 60.0  # `/listar` e mensagens efêmeras com select
HINT_TTL: Final[float] = 12.0  # dica pública do `/vincular` (rolagem no chat) some depois disso
EPHEMERAL_TIMEOUT: Final[float] = LIST_TTL  # o select para de responder quando a mensagem some
CHOICE_TIMEOUT: Final[float] = 180.0
_INITIATIVE_INPUT_LIMIT: Final[int] = 100
DEFAULT_NPC_INITIATIVE: Final[str] = "1d20"
_SELECT_LABEL_LIMIT: Final[int] = 100
_MODAL_TITLE_LIMIT: Final[int] = 45
_POI_INPUT_LIMIT: Final[int] = 4000
_NO_PING: Final[discord.AllowedMentions] = discord.AllowedMentions.none()

Interaction = discord.Interaction[discord.Client]

MSG_NO_ORDER: Final[str] = "Não há ordem de jogada ativa neste canal. Use `/ordem`."
MSG_GENERIC_ERROR: Final[str] = "⚠️ Algo deu errado ao processar esta ação. Tente de novo."
MSG_STALE_PANEL: Final[str] = (
    "Este painel está desatualizado. Use o painel mais recente, no fim do chat."
)
MSG_EMPTY_ORDER: Final[str] = (
    "A ordem ainda está vazia: quem tem personagem vinculado entra ao rolar os dados, e o "
    "mestre adiciona NPCs com 👤."
)
MSG_FIRST_TURN: Final[str] = "Já está no primeiro da rodada 1: não há para onde voltar."
MSG_COLLECTING: Final[str] = "A rodada ainda não começou: aperte ▶️ primeiro."
MSG_ALREADY_STARTED: Final[str] = "A rodada já começou: as iniciativas estão travadas."
MSG_REOPENED: Final[str] = "A entrada está reaberta: aperte ▶️ para fechar a entrada primeiro."
MSG_REOPEN_COLLECTING: Final[str] = (
    "A coleta ainda está aberta: quem chegou agora já entra ao rolar os dados."
)
MSG_ALREADY_REOPENED: Final[str] = (
    "A entrada já está reaberta: quem chegou depois entra ao rolar. Aperte ▶️ para fechá-la."
)
MSG_GONE: Final[str] = "Esse participante não está mais na ordem."
MSG_GM_ONLY: Final[str] = (
    "Só o mestre deste chat (mesa, ordem ou quem pode Gerenciar Mensagens) pode fazer isso."
)
MSG_FULL: Final[str] = f"A ordem já tem o máximo de {MAX_PARTICIPANTS} participantes."
HINT_NO_CHARACTER: Final[str] = (
    "Dica: Está tentando entrar na iniciativa? "
    "Rode `/vincular [nome]` para adicionar um personagem."
)


def _short(text: str, limit: int = _SELECT_LABEL_LIMIT) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _escape(text: str) -> str:
    return discord.utils.escape_markdown(text)


def normalize_name(text: str) -> str:
    """Espaços colapsados e `strip` (nomes de personagem: `/vincular` e `/editar`)."""
    return " ".join(text.split())


def is_gm(scene: Scene, user_id: int, permissions: discord.Permissions) -> bool:
    """Mestre da ordem = o `gm_user_id` da cena ou quem tem "Gerenciar Mensagens" no canal.

    Enquanto há ordem ativa, o `gm_user_id` dela é mantido igual ao da mesa do canal
    (`/ordem` e `/mestre`), então os botões conferem só a cena.
    """
    return user_id == scene.gm_user_id or permissions.manage_messages


def is_channel_gm(
    table: GameTable | None,
    scene: Scene | None,
    user_id: int,
    permissions: discord.Permissions,
) -> bool:
    """"Mestre" do canal (v4.2): mestre da mesa, mestre da ordem ativa ou quem tem
    "Gerenciar Mensagens" nesse canal."""
    if permissions.manage_messages:
        return True
    if table is not None and table.gm_user_id == user_id:
        return True
    return scene is not None and scene.gm_user_id == user_id


def _is_gm(scene: Scene, interaction: Interaction) -> bool:
    return is_gm(scene, interaction.user.id, interaction.permissions)


def _in_order(scene: Scene, user_id: int) -> bool:
    return any(participant.user_id == user_id for participant in scene.participants)


def ping_for(user_id: int | None) -> discord.AllowedMentions:
    """Menção restrita a um único usuário (ou nenhuma)."""
    if user_id is None:
        return _NO_PING
    return discord.AllowedMentions(
        everyone=False, roles=False, users=[discord.Object(id=user_id)], replied_user=False
    )


# --------------------------------------------------------------------------- segundo plano

# Referência forte às tarefas em segundo plano: o `asyncio` só guarda referência fraca, e
# uma tarefa sem dono pode ser coletada no meio. `cancel_background_tasks` (no `close` do
# bot) cancela as que ainda estiverem esperando.
_background_tasks: set[asyncio.Task[None]] = set()


async def _guarded(coroutine: Coroutine[Any, Any, object], what: str) -> None:
    try:
        await coroutine
    except asyncio.CancelledError:
        raise
    except discord.NotFound:
        pass  # já apagada / já dispensada pelo usuário
    except Exception:
        # Token expirado, sem permissão, rede: nunca vira erro para o usuário.
        log.debug("Falhou em segundo plano: %s.", what, exc_info=True)


def spawn_background(coroutine: Coroutine[Any, Any, object], what: str) -> asyncio.Task[None]:
    """Roda `coroutine` em segundo plano, guardando a referência e engolindo qualquer erro."""
    task = asyncio.get_running_loop().create_task(_guarded(coroutine, what))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return task


def cancel_background_tasks() -> None:
    """Cancela as tarefas pendentes (exclusões agendadas): nada fica pendurado no `close`."""
    for task in list(_background_tasks):
        task.cancel()
    _background_tasks.clear()


async def _after(delay: float, action: Callable[[], Awaitable[object]]) -> None:
    if delay > 0:
        await asyncio.sleep(delay)
    await action()


def delete_original_later(interaction: Interaction, delay: float) -> None:
    """Apaga a resposta original da interação depois de `delay` segundos (segundo plano).

    Só para interações cuja resposta original é a mensagem efêmera do bot
    (`send_message`, `edit_message` de um select efêmero, `defer` com "pensando"). Nunca
    depois de `defer()` sem "pensando" num botão do painel: lá a "original" é o painel.
    """
    spawn_background(
        _after(delay, interaction.delete_original_response), "apagar resposta efêmera"
    )


def delete_message_later(message: discord.abc.Snowflake | None, delay: float) -> None:
    """Apaga uma mensagem (ex.: follow-up efêmero) depois de `delay` segundos."""
    delete = getattr(message, "delete", None)
    if message is None or delete is None:
        return
    spawn_background(_after(delay, delete), "apagar mensagem efêmera")


async def reply_ephemeral(
    interaction: Interaction,
    text: str,
    *,
    ttl: float = EPHEMERAL_TTL,
    view: discord.ui.View | None = None,
) -> None:
    """Responde efêmero (sem notificar) e agenda a exclusão em `ttl` segundos.

    Interação ainda não reconhecida → `send_message` e, depois, `delete_original_response`.
    Já reconhecida → follow-up efêmero (`wait=True`, para ter o id) e, depois, a exclusão
    dessa mensagem pelo webhook da interação.
    """
    extra: dict[str, Any] = {} if view is None else {"view": view}
    if interaction.response.is_done():
        message = await interaction.followup.send(
            text, ephemeral=True, allowed_mentions=_NO_PING, wait=True, **extra
        )
        delete_message_later(message, ttl)
    else:
        await interaction.response.send_message(
            text, ephemeral=True, allowed_mentions=_NO_PING, **extra
        )
        delete_original_later(interaction, ttl)


async def _report_error(interaction: Interaction, error: Exception) -> None:
    log.exception("Erro numa interação do painel.", exc_info=error)
    try:
        await reply_ephemeral(interaction, MSG_GENERIC_ERROR)
    except discord.HTTPException:
        log.warning("Não consegui avisar o usuário sobre o erro.", exc_info=True)


async def _delete_quietly(message: discord.Message | discord.PartialMessage | None) -> None:
    if message is None:
        return
    try:
        await message.delete()
    except discord.NotFound:
        pass
    except discord.HTTPException:
        log.warning("Não consegui apagar a mensagem %s.", message.id, exc_info=True)


# --------------------------------------------------------------------------- painel


class TrackerView(discord.ui.View):
    """View persistente: `timeout=None`, `custom_id` fixos e sempre os oito botões.

    Todos cinza (`secondary`), sem texto (`label=None`), só com o emoji. Registrada no
    `setup_hook`, para que cliques em painéis já postados funcionem depois de um reinício.
    """

    def __init__(self, service: SceneService) -> None:
        super().__init__(timeout=None)
        self.service = service

    async def on_error(
        self, interaction: Interaction, error: Exception, item: discord.ui.Item[Any], /
    ) -> None:
        await _report_error(interaction, error)

    # A ordem de declaração é a ordem dos botões: ⏪ ▶️ ⏩ (linha 0), 👤 🩸 🔎 ➕ ❌ (linha 1).

    @discord.ui.button(emoji="⏪", style=discord.ButtonStyle.secondary, custom_id=PREV_ID, row=0)
    async def prev_button(
        self, interaction: Interaction, button: discord.ui.Button[TrackerView]
    ) -> None:
        await self._turn_action(interaction, PREV_ID)

    @discord.ui.button(emoji="▶️", style=discord.ButtonStyle.secondary, custom_id=START_ID, row=0)
    async def start_button(
        self, interaction: Interaction, button: discord.ui.Button[TrackerView]
    ) -> None:
        await self._turn_action(interaction, START_ID)

    @discord.ui.button(emoji="⏩", style=discord.ButtonStyle.secondary, custom_id=NEXT_ID, row=0)
    async def next_button(
        self, interaction: Interaction, button: discord.ui.Button[TrackerView]
    ) -> None:
        await self._turn_action(interaction, NEXT_ID)

    @discord.ui.button(emoji="👤", style=discord.ButtonStyle.secondary, custom_id=NPC_ID, row=1)
    async def npc_button(
        self, interaction: Interaction, button: discord.ui.Button[TrackerView]
    ) -> None:
        await self._open_npc_modal(interaction)

    @discord.ui.button(emoji="🩸", style=discord.ButtonStyle.secondary, custom_id=STATE_ID, row=1)
    async def state_button(
        self, interaction: Interaction, button: discord.ui.Button[TrackerView]
    ) -> None:
        await self._open_state_picker(interaction)

    @discord.ui.button(emoji="🔎", style=discord.ButtonStyle.secondary, custom_id=POI_ID, row=1)
    async def poi_button(
        self, interaction: Interaction, button: discord.ui.Button[TrackerView]
    ) -> None:
        await self._open_poi_modal(interaction)

    @discord.ui.button(emoji="➕", style=discord.ButtonStyle.secondary, custom_id=REOPEN_ID, row=1)
    async def reopen_button(
        self, interaction: Interaction, button: discord.ui.Button[TrackerView]
    ) -> None:
        await self._reopen(interaction)

    @discord.ui.button(emoji="❌", style=discord.ButtonStyle.secondary, custom_id=END_ID, row=1)
    async def end_button(
        self, interaction: Interaction, button: discord.ui.Button[TrackerView]
    ) -> None:
        await self._end(interaction)

    # ----------------------------------------------------------------------- ▶️ ⏩ ⏪

    async def _turn_action(self, interaction: Interaction, action: str) -> None:
        """▶️ (mestre), ⏩ (mestre ou quem é a vez) e ⏪ (mestre): muda e reposta."""
        channel_id = interaction.channel_id
        clicked = interaction.message
        if channel_id is None or clicked is None:
            return
        # Reconhece já (o lock pode demorar); os avisos seguem como follow-up efêmero.
        await interaction.response.defer()
        coordinator = self.service.coordinator
        async with coordinator.lock(channel_id):
            scene = await self.service.sessions.get_by_channel(channel_id)
            if scene is None:
                await reply_ephemeral(interaction, MSG_NO_ORDER)
                return
            if clicked.id != scene.tracker_message_id:
                # Clique num painel antigo (ex.: duas pessoas clicaram juntas): sem efeito.
                await reply_ephemeral(interaction, MSG_STALE_PANEL)
                return
            gm = _is_gm(scene, interaction)
            if action == NEXT_ID:
                allowed = gm or turn_roller_id(scene) == interaction.user.id
                denied = "Só o mestre ou o jogador da vez podem passar o turno."
            else:
                allowed = gm
                denied = (
                    "Só o mestre pode iniciar a rodada."
                    if action == START_ID
                    else "Só o mestre pode voltar o turno."
                )
            if not allowed:
                await reply_ephemeral(interaction, denied)
                return
            warning = self._apply_turn_action(scene, action)
            if warning is not None:
                await reply_ephemeral(interaction, warning)
                return
            scene = await self.service.sessions.save(scene)
            coordinator.mark_reposted(channel_id)
            await self.service.publish(scene, allowed_mentions=ping_for(turn_roller_id(scene)))

    @staticmethod
    def _apply_turn_action(scene: Scene, action: str) -> str | None:
        """Aplica o botão na cena; devolve o aviso (e não muda nada) quando não dá.

        `▶️` vale na coleta (ordena e começa a rodada 1) e na entrada reaberta (fecha a
        entrada; a rodada e a vez seguem de onde estavam). `⏩` e `⏪` só na fase `ACTIVE`.
        """
        if action == START_ID:
            if scene.phase == ScenePhase.ACTIVE:
                return MSG_ALREADY_STARTED
            if not scene.participants:
                return MSG_EMPTY_ORDER
            start_round(scene)
            return None
        if scene.phase == ScenePhase.COLLECTING:
            return MSG_COLLECTING
        if scene.phase == ScenePhase.REOPENED:
            return MSG_REOPENED
        if not scene.participants:
            return MSG_EMPTY_ORDER
        if action == NEXT_ID:
            pass_turn(scene)
            return None
        if not back_turn(scene):
            return MSG_FIRST_TURN
        return None

    # ----------------------------------------------------------------------- 👤

    async def _open_npc_modal(self, interaction: Interaction) -> None:
        channel_id = interaction.channel_id
        if channel_id is None:
            return
        scene = await self.service.sessions.get_by_channel(channel_id)
        if scene is None:
            await reply_ephemeral(interaction, MSG_NO_ORDER)
            return
        if not _is_gm(scene, interaction):
            await reply_ephemeral(interaction, "Só o mestre pode adicionar NPCs.")
            return
        if len(scene.participants) >= MAX_PARTICIPANTS:
            await reply_ephemeral(interaction, MSG_FULL)
            return
        await interaction.response.send_modal(NpcModal(self.service, channel_id))

    # ----------------------------------------------------------------------- 🩸

    async def _open_state_picker(self, interaction: Interaction) -> None:
        channel_id = interaction.channel_id
        if channel_id is None:
            return
        scene = await self.service.sessions.get_by_channel(channel_id)
        if scene is None:
            await reply_ephemeral(interaction, MSG_NO_ORDER)
            return
        if not scene.participants:
            await reply_ephemeral(interaction, MSG_EMPTY_ORDER)
            return
        if _is_gm(scene, interaction):
            editable = list(scene.participants)
        else:
            editable = [p for p in scene.participants if p.user_id == interaction.user.id]
        editable = [participant for participant in editable if participant.id is not None]
        if not editable:
            await reply_ephemeral(
                interaction,
                "Só o mestre (qualquer linha) ou o jogador (a própria linha) podem editar o "
                "estado.",
            )
            return
        if len(editable) == 1:
            await interaction.response.send_modal(
                StateModal(self.service, channel_id, editable[0])
            )
            return
        await reply_ephemeral(
            interaction,
            "De quem é o estado?",
            ttl=LIST_TTL,
            view=StatePickerView(self.service, channel_id, editable, origin=interaction),
        )

    # ----------------------------------------------------------------------- 🔎

    async def _open_poi_modal(self, interaction: Interaction) -> None:
        channel_id = interaction.channel_id
        if channel_id is None:
            return
        scene = await self.service.sessions.get_by_channel(channel_id)
        if scene is None:
            await reply_ephemeral(interaction, MSG_NO_ORDER)
            return
        if not (_is_gm(scene, interaction) or _in_order(scene, interaction.user.id)):
            await reply_ephemeral(
                interaction,
                "Só o mestre ou quem está na ordem pode mexer nos pontos de interesse.",
            )
            return
        await interaction.response.send_modal(
            PoiModal(self.service, channel_id, [point.text for point in scene.points_of_interest])
        )

    # ----------------------------------------------------------------------- ➕

    async def _reopen(self, interaction: Interaction) -> None:
        """➕ (mestre): reabre a entrada com a rodada em andamento, para quem chegou depois.

        Atualiza o painel no lugar, sem notificar e sem confirmação (o cabeçalho passa a
        mostrar `➕ AGUARDANDO INICIATIVA...`). Fora da fase `ACTIVE` → aviso efêmero.
        """
        channel_id = interaction.channel_id
        if channel_id is None:
            return
        await interaction.response.defer()
        async with self.service.coordinator.lock(channel_id):
            scene = await self.service.sessions.get_by_channel(channel_id)
            if scene is None:
                await reply_ephemeral(interaction, MSG_NO_ORDER)
                return
            if not _is_gm(scene, interaction):
                await reply_ephemeral(interaction, "Só o mestre pode reabrir a entrada.")
                return
            if not reopen_collection(scene):
                await reply_ephemeral(
                    interaction,
                    MSG_REOPEN_COLLECTING
                    if scene.phase == ScenePhase.COLLECTING
                    else MSG_ALREADY_REOPENED,
                )
                return
            scene = await self.service.sessions.save(scene)
            await self.service.refresh(scene)

    # ----------------------------------------------------------------------- ❌

    async def _end(self, interaction: Interaction) -> None:
        """Finaliza: o painel vira histórico (`ENCERRADO ✅`, sem botões); a cena sai do banco."""
        channel_id = interaction.channel_id
        clicked = interaction.message
        if channel_id is None or clicked is None:
            return
        await interaction.response.defer()
        coordinator = self.service.coordinator
        async with coordinator.lock(channel_id):
            scene = await self.service.sessions.get_by_channel(channel_id)
            if scene is None:
                await reply_ephemeral(interaction, MSG_NO_ORDER)
                return
            if clicked.id != scene.tracker_message_id:
                await reply_ephemeral(interaction, MSG_STALE_PANEL)
                return
            if not _is_gm(scene, interaction):
                await reply_ephemeral(interaction, "Só o mestre pode finalizar a sessão.")
                return
            await self.service.close(scene)
        # Fora do lock: esquece contador, lock e época do canal. Sem confirmação: o painel
        # virou histórico (`ENCERRADO ✅`) e isso já aparece no chat.
        coordinator.discard(channel_id)


# --------------------------------------------------------------------------- 👤 NPC


def roll_secret_initiative(text: str) -> int:
    """Avalia o campo de iniciativa do modal do `👤`, sem postar nada.

    Aceita expressão de dados ou número fixo (`1d20`, `1d20+3`, `2d20kh1`, `15`); o `&` na
    frente é desnecessário. Com dados, vale `capture_value`; sem dados, o total da última
    linha arredondado para baixo. O resultado é limitado como as rolagens do chat.
    Expressão inválida → `DiceParseError` (com a mensagem para o mestre).
    """
    from bot.ui.tracker import clamp_roll  # import tardio: `tracker` importa este módulo

    request = parse_roll(text, require_dice=False)
    if request is None:
        raise DiceParseError(
            "Iniciativa inválida. Use uma expressão de dados ou um número, como `1d20`, "
            "`1d20+3` ou `15`."
        )
    outcome = roll(request)
    value = capture_value(outcome)
    if value is None:
        value = math.floor(outcome.lines[-1].total)
    return clamp_roll(value)


class NpcModal(discord.ui.Modal):
    """Nome do NPC + iniciativa rolada em segredo (nada aparece no chat além do painel)."""

    def __init__(self, service: SceneService, channel_id: int) -> None:
        super().__init__(title="Adicionar NPC")
        self.service = service
        self.channel_id = channel_id
        self.name_input: discord.ui.TextInput[NpcModal] = discord.ui.TextInput(
            style=discord.TextStyle.short,
            placeholder="Ex.: Goblin Arqueiro",
            required=True,
            min_length=1,
            max_length=MAX_NAME_LENGTH,
        )
        self.add_item(
            discord.ui.Label(
                text="Nome do NPC",
                description="Nome repetido ganha número: Goblin, Goblin 2…",
                component=self.name_input,
            )
        )
        self.initiative_input: discord.ui.TextInput[NpcModal] = discord.ui.TextInput(
            style=discord.TextStyle.short,
            default=DEFAULT_NPC_INITIATIVE,
            placeholder="Ex.: 1d20, 1d20+3, 2d20kh1 ou 15",
            required=True,
            min_length=1,
            max_length=_INITIATIVE_INPUT_LIMIT,
        )
        self.add_item(
            discord.ui.Label(
                text="Iniciativa",
                description="Rolada em segredo: só o resultado aparece na tabela.",
                component=self.initiative_input,
            )
        )

    async def on_error(self, interaction: Interaction, error: Exception, /) -> None:
        await _report_error(interaction, error)

    async def on_submit(self, interaction: Interaction, /) -> None:
        name = " ".join(self.name_input.value.split())[:MAX_NAME_LENGTH]
        if not name:
            await reply_ephemeral(interaction, "O nome do NPC não pode ficar vazio.")
            return
        try:
            initiative = roll_secret_initiative(self.initiative_input.value)
        except DiceParseError as error:
            await reply_ephemeral(interaction, f"❌ {' '.join(str(error).split())}")
            return
        # Só reconhece (sem "pensando"): o NPC aparece no painel; nenhuma mensagem no chat.
        await interaction.response.defer()
        async with self.service.coordinator.lock(self.channel_id):
            scene = await self.service.sessions.get_by_channel(self.channel_id)
            if scene is None:
                await reply_ephemeral(interaction, MSG_NO_ORDER)
                return
            if not _is_gm(scene, interaction):
                await reply_ephemeral(interaction, "Só o mestre pode adicionar NPCs.")
                return
            if add_npc(scene, name, initiative) is None:
                await reply_ephemeral(interaction, MSG_FULL)
                return
            scene = await self.service.sessions.save(scene)
            await self.service.refresh(scene)


# --------------------------------------------------------------------------- 🩸 estado


class StatePickerView(discord.ui.View):
    """Select efêmero do `🩸`. Some em `LIST_TTL`, ou logo depois da escolha (o modal abre)."""

    def __init__(
        self,
        service: SceneService,
        channel_id: int,
        participants: list[Participant],
        *,
        origin: Interaction | None = None,
    ) -> None:
        super().__init__(timeout=EPHEMERAL_TIMEOUT)
        self.service = service
        self.channel_id = channel_id
        # Interação do `🩸`: a resposta original dela é esta mensagem efêmera do select.
        self.origin = origin
        options = [
            discord.SelectOption(
                label=_short(f"{position}. {participant.name}"),
                value=str(participant.id),
                description=_short(participant.note) if participant.note else None,
            )
            for position, participant in enumerate(participants[:25], start=1)
        ]
        select: discord.ui.Select[StatePickerView] = discord.ui.Select(
            placeholder="Personagem…", options=options, min_values=1, max_values=1
        )
        select.callback = self._on_select  # type: ignore[method-assign]
        self.select = select
        self.add_item(select)

    async def on_error(
        self, interaction: Interaction, error: Exception, item: discord.ui.Item[Any], /
    ) -> None:
        await _report_error(interaction, error)

    async def _on_select(self, interaction: Interaction) -> None:
        participant_id = int(self.select.values[0])
        scene = await self.service.sessions.get_by_channel(self.channel_id)
        participant = None
        if scene is not None:
            participant = next((p for p in scene.participants if p.id == participant_id), None)
        if participant is None:
            await reply_ephemeral(interaction, MSG_GONE)
            return
        # O select some quando o modal for enviado (não antes: o modal nasce desta mensagem).
        await interaction.response.send_modal(
            StateModal(self.service, self.channel_id, participant, picker=self.origin)
        )


class StateModal(discord.ui.Modal):
    def __init__(
        self,
        service: SceneService,
        channel_id: int,
        participant: Participant,
        *,
        picker: Interaction | None = None,
    ) -> None:
        super().__init__(title=_short(f"Estado — {participant.name}", _MODAL_TITLE_LIMIT))
        self.service = service
        self.channel_id = channel_id
        self.participant_id = participant.id
        # Interação do `🩸` que mostrou o select de personagem (se houve): apagada no envio.
        self.picker = picker
        self.note_input: discord.ui.TextInput[StateModal] = discord.ui.TextInput(
            style=discord.TextStyle.short,
            default=participant.note or None,
            placeholder="Ex.: Machucado, Desmaiado, Escondido…",
            required=False,
            max_length=MAX_NOTE_LENGTH,
        )
        self.add_item(
            discord.ui.Label(
                text="Estado atual",
                description="Deixe vazio para limpar.",
                component=self.note_input,
            )
        )

    async def on_error(self, interaction: Interaction, error: Exception, /) -> None:
        await _report_error(interaction, error)

    async def on_submit(self, interaction: Interaction, /) -> None:
        # Só reconhece (sem "pensando"): o estado novo aparece no painel, sem confirmação.
        await interaction.response.defer()
        if self.picker is not None:
            delete_original_later(self.picker, 0)
        note = " ".join(self.note_input.value.split())[:MAX_NOTE_LENGTH]
        async with self.service.coordinator.lock(self.channel_id):
            scene = await self.service.sessions.get_by_channel(self.channel_id)
            if scene is None:
                await reply_ephemeral(interaction, MSG_NO_ORDER)
                return
            participant = next(
                (p for p in scene.participants if p.id == self.participant_id), None
            )
            if participant is None:
                await reply_ephemeral(interaction, MSG_GONE)
                return
            if not (_is_gm(scene, interaction) or participant.user_id == interaction.user.id):
                await reply_ephemeral(interaction, "Você não pode editar o estado desse personagem.")
                return
            participant.note = note
            scene = await self.service.sessions.save(scene)
            await self.service.refresh(scene)


# --------------------------------------------------------------------------- 🔎 pontos de interesse


class PoiModal(discord.ui.Modal):
    """Um campo de parágrafo com os pontos atuais, um por linha: o envio substitui a lista."""

    def __init__(self, service: SceneService, channel_id: int, texts: list[str]) -> None:
        super().__init__(title="Pontos de Interesse")
        self.service = service
        self.channel_id = channel_id
        current = "\n".join(texts)[:_POI_INPUT_LIMIT]
        self.text_input: discord.ui.TextInput[PoiModal] = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            default=current or None,
            placeholder="Cama\nArmário\nPegadas molhadas perto da janela",
            required=False,
            max_length=_POI_INPUT_LIMIT,
        )
        self.add_item(
            discord.ui.Label(
                text="Um ponto por linha (ou separados por vírgula)",
                description="Apague uma linha para remover o ponto. Tudo vazio limpa a lista.",
                component=self.text_input,
            )
        )

    async def on_error(self, interaction: Interaction, error: Exception, /) -> None:
        await _report_error(interaction, error)

    async def on_submit(self, interaction: Interaction, /) -> None:
        # Só reconhece (sem "pensando"): a lista nova aparece no painel, sem confirmação.
        await interaction.response.defer()
        texts = parse_points_of_interest(self.text_input.value)
        async with self.service.coordinator.lock(self.channel_id):
            scene = await self.service.sessions.get_by_channel(self.channel_id)
            if scene is None:
                await reply_ephemeral(interaction, MSG_NO_ORDER)
                return
            if not (_is_gm(scene, interaction) or _in_order(scene, interaction.user.id)):
                await reply_ephemeral(interaction, "Você não pode mexer nos pontos de interesse.")
                return
            scene.points_of_interest = [PointOfInterest(text=text) for text in texts]
            scene = await self.service.sessions.save(scene)
            await self.service.refresh(scene)


# --------------------------------------------------------------------------- escolha de personagem


def choice_prompt(user_id: int, value: int) -> str:
    """Texto da mensagem do select de personagem (fase de coleta), com a dica do `/principal`."""
    return (
        f"🎲 <@{user_id}>, qual personagem entra na ordem com `[{format_roll(value)}]`?\n"
        "-# Dica: com `/principal` você escolhe quem entra sem esta pergunta."
    )


class CharacterChoiceView(discord.ui.View):
    """Select dos personagens de quem rolou, numa mensagem comum (não é interação).

    Só quem rolou pode escolher. A mensagem é apagada depois da escolha ou em 180 s. O valor
    da rolagem acompanha a view.
    """

    def __init__(
        self,
        service: SceneService,
        *,
        channel_id: int,
        user_id: int,
        value: int,
        characters: list[Character],
    ) -> None:
        super().__init__(timeout=CHOICE_TIMEOUT)
        self.service = service
        self.channel_id = channel_id
        self.user_id = user_id
        self.value = value
        self.message: discord.Message | None = None
        options = [
            discord.SelectOption(label=_short(character.name), value=str(character.id))
            for character in characters[:25]
            if character.id is not None
        ]
        select: discord.ui.Select[CharacterChoiceView] = discord.ui.Select(
            placeholder="Personagem…", options=options, min_values=1, max_values=1
        )
        select.callback = self._on_select  # type: ignore[method-assign]
        self.select = select
        self.add_item(select)

    async def interaction_check(self, interaction: Interaction, /) -> bool:
        if interaction.user.id != self.user_id:
            await reply_ephemeral(interaction, "Só quem rolou pode escolher o personagem.")
            return False
        return True

    async def on_error(
        self, interaction: Interaction, error: Exception, item: discord.ui.Item[Any], /
    ) -> None:
        await _report_error(interaction, error)

    async def on_timeout(self) -> None:
        await _delete_quietly(self.message)

    async def _on_select(self, interaction: Interaction) -> None:
        character_id = int(self.select.values[0])
        # Só reconhece (sem "pensando"): deu certo → o personagem aparece no painel e esta
        # mensagem some, sem confirmação; não deu → aviso efêmero.
        await interaction.response.defer()
        self.stop()
        warning: str | None = None
        async with self.service.coordinator.lock(self.channel_id):
            scene = await self.service.sessions.get_by_channel(self.channel_id)
            character = await _find_character(
                self.service.characters, scene, self.user_id, character_id
            )
            if scene is None:
                warning = MSG_NO_ORDER
            elif character is None:
                warning = "Esse personagem não está mais vinculado a você."
            elif not join_character(scene, character, self.value):
                warning = (
                    "Não deu para entrar: a entrada da ordem está fechada (▶️), você já está "
                    "na ordem ou ela está cheia."
                )
            else:
                scene = await self.service.sessions.save(scene)
                await self.service.refresh(scene)
        await _delete_quietly(self.message or interaction.message)
        if warning is not None:
            await reply_ephemeral(interaction, warning)


async def _find_character(
    characters: CharacterRepository, scene: Scene | None, user_id: int, character_id: int
) -> Character | None:
    if scene is None:
        return None
    owned = await characters.list_by_owner(scene.guild_id, user_id)
    return next((character for character in owned if character.id == character_id), None)


# --------------------------------------------------------------------------- /desvincular


class UnlinkView(discord.ui.View):
    """Select efêmero com os personagens do alvo do `/desvincular` (quem usou o comando ou,
    v4.2, o `jogador` indicado pelo mestre). `user_id` é o DONO dos personagens.

    Efêmero: só quem abriu o comando vê e usa o select.
    """

    def __init__(
        self,
        characters: CharacterRepository,
        *,
        guild_id: int,
        user_id: int,
        owned: list[Character],
        owner_label: str | None = None,
    ) -> None:
        super().__init__(timeout=EPHEMERAL_TIMEOUT)
        self.characters = characters
        self.guild_id = guild_id
        self.user_id = user_id
        # `None` = o próprio usuário ("você"); senão, a menção do jogador alvo.
        self.owner_label = owner_label
        options = [
            discord.SelectOption(label=_short(f"{position}. {character.name}"), value=str(character.id))
            for position, character in enumerate(owned[:25], start=1)
            if character.id is not None
        ]
        self.names = {str(character.id): character.name for character in owned}
        select: discord.ui.Select[UnlinkView] = discord.ui.Select(
            placeholder="Personagem para desvincular…", options=options, min_values=1, max_values=1
        )
        select.callback = self._on_select  # type: ignore[method-assign]
        self.select = select
        self.add_item(select)

    async def on_error(
        self, interaction: Interaction, error: Exception, item: discord.ui.Item[Any], /
    ) -> None:
        await _report_error(interaction, error)

    async def _on_select(self, interaction: Interaction) -> None:
        value = self.select.values[0]
        removed = await self.characters.unlink(self.guild_id, self.user_id, int(value))
        name = _escape(self.names.get(value, "?"))
        whom = "você" if self.owner_label is None else self.owner_label
        text = (
            f"🗑️ **{name}** foi desvinculado."
            if removed
            else f"**{name}** já não estava vinculado a {whom}."
        )
        self.stop()
        # A mensagem do select vira a confirmação e some em `EPHEMERAL_TTL`.
        await interaction.response.edit_message(content=text, view=None)
        delete_original_later(interaction, EPHEMERAL_TTL)


# --------------------------------------------------------------------------- /editar (v4.3)

MSG_NOT_LINKED: Final[str] = "Esse personagem não está mais vinculado."


def rename_problem(
    owned: list[Character], character_id: int, name: str, *, owner_label: str | None = None
) -> str | None:
    """Por que `character_id` não pode passar a se chamar `name` (já normalizado), ou `None`.

    Mudar só maiúsculas/minúsculas do próprio personagem é permitido: o duplicado é
    conferido só contra os OUTROS personagens do dono.
    """
    current = next((character for character in owned if character.id == character_id), None)
    if current is None:
        return MSG_NOT_LINKED
    if not 1 <= len(name) <= MAX_NAME_LENGTH:
        return f"O nome precisa ter de 1 a {MAX_NAME_LENGTH} caracteres."
    if name == current.name:
        return f"O nome já é **{_escape(name)}**: nada mudou."
    key = name.strip().casefold()
    other = next(
        (
            character
            for character in owned
            if character.id != character_id and character.name.strip().casefold() == key
        ),
        None,
    )
    if other is not None:
        whose = "Você já tem" if owner_label is None else f"{owner_label} já tem"
        return f"❌ {whose} outro personagem chamado **{_escape(other.name)}**."
    return None


def rename_confirmation(old: str, new: str, *, owner_label: str | None = None) -> str:
    """Confirmação do `/editar`."""
    change = f"**{_escape(old)}** agora se chama **{_escape(new)}**."
    if owner_label is None:
        return f"✏️ {change}"
    return f"✏️ Personagem de {owner_label}: {change}"


class EditCharacterView(discord.ui.View):
    """Select efêmero do `/editar`: ao escolher, abre o `RenameModal`. `user_id` é o DONO
    dos personagens (quem usou o comando ou o `jogador` indicado pelo mestre)."""

    def __init__(
        self,
        characters: CharacterRepository,
        *,
        guild_id: int,
        user_id: int,
        owned: list[Character],
        owner_label: str | None = None,
        service: SceneService | None = None,
    ) -> None:
        super().__init__(timeout=EPHEMERAL_TIMEOUT)
        self.characters = characters
        self.guild_id = guild_id
        self.user_id = user_id
        self.owned = owned
        # `None` = o próprio usuário ("você"); senão, a menção do jogador alvo.
        self.owner_label = owner_label
        # Para levar o nome novo às ordens abertas; `None` = nenhuma ordem é atualizada.
        self.service = service
        options = [
            discord.SelectOption(label=_short(f"{position}. {character.name}"), value=str(character.id))
            for position, character in enumerate(owned[:25], start=1)
            if character.id is not None
        ]
        select: discord.ui.Select[EditCharacterView] = discord.ui.Select(
            placeholder="Personagem para editar…", options=options, min_values=1, max_values=1
        )
        select.callback = self._on_select  # type: ignore[method-assign]
        self.select = select
        self.add_item(select)

    async def on_error(
        self, interaction: Interaction, error: Exception, item: discord.ui.Item[Any], /
    ) -> None:
        await _report_error(interaction, error)

    async def _on_select(self, interaction: Interaction) -> None:
        character_id = int(self.select.values[0])
        character = next((c for c in self.owned if c.id == character_id), None)
        if character is None:
            await reply_ephemeral(interaction, MSG_NOT_LINKED)
            return
        # A mensagem do select vira a confirmação quando o modal for enviado.
        await interaction.response.send_modal(
            RenameModal(
                self.characters,
                guild_id=self.guild_id,
                user_id=self.user_id,
                character=character,
                owned=self.owned,
                owner_label=self.owner_label,
                service=self.service,
            )
        )


class RenameModal(discord.ui.Modal):
    """Modal do `/editar` com o nome atual preenchido (v4.3)."""

    def __init__(
        self,
        characters: CharacterRepository,
        *,
        guild_id: int,
        user_id: int,
        character: Character,
        owned: list[Character],
        owner_label: str | None = None,
        service: SceneService | None = None,
    ) -> None:
        super().__init__(title="Editar personagem")
        self.characters = characters
        self.guild_id = guild_id
        self.user_id = user_id
        self.character = character
        self.character_id = character.id
        self.owned = owned
        self.owner_label = owner_label
        self.service = service
        # Mesmo formato dos outros modais (campo dentro de um `Label`), já usado em produção.
        self.name_input: discord.ui.TextInput[RenameModal] = discord.ui.TextInput(
            style=discord.TextStyle.short,
            default=character.name,
            required=True,
            min_length=1,
            max_length=MAX_NAME_LENGTH,
        )
        self.add_item(discord.ui.Label(text="Novo nome", component=self.name_input))

    async def on_error(self, interaction: Interaction, error: Exception, /) -> None:
        await _report_error(interaction, error)

    async def _finish(self, interaction: Interaction, text: str) -> None:
        """A mensagem do select vira `text` e some em `EPHEMERAL_TTL`; se não der para
        editá-la, resposta efêmera comum."""
        try:
            await interaction.response.edit_message(content=text, view=None)
        except discord.HTTPException:
            log.warning("Não consegui editar a mensagem do /editar.", exc_info=True)
        else:
            delete_original_later(interaction, EPHEMERAL_TTL)
            return
        await reply_ephemeral(interaction, text)

    async def on_submit(self, interaction: Interaction, /) -> None:
        name = normalize_name(self.name_input.value)
        character_id = self.character_id if self.character_id is not None else -1
        # A lista do select pode estar velha: recarrega.
        owned = await self.characters.list_by_owner(self.guild_id, self.user_id)
        problem = rename_problem(owned, character_id, name, owner_label=self.owner_label)
        if problem is not None:
            await self._finish(interaction, problem)
            return
        old = next(c.name for c in owned if c.id == character_id)
        if not await self.characters.rename(self.guild_id, self.user_id, character_id, name):
            await self._finish(interaction, MSG_NOT_LINKED)
            return
        # Responde antes de mexer nos painéis (a interação tem 3 s para ser respondida).
        await self._finish(
            interaction, rename_confirmation(old, name, owner_label=self.owner_label)
        )
        if self.service is not None:
            try:
                await self.service.rename_character(self.guild_id, character_id, name)
            except Exception:
                log.exception(
                    "Personagem %s renomeado, mas falhou a atualização das ordens abertas.",
                    character_id,
                )


# --------------------------------------------------------------------------- /principal

NO_DEFAULT_VALUE: Final[str] = "none"
NO_DEFAULT_LABEL: Final[str] = "Nenhum (perguntar sempre)"


class DefaultCharacterView(discord.ui.View):
    """Select efêmero do `/principal`: um dos personagens ou "Nenhum (perguntar sempre)".

    O principal vale só no canal `channel_id` (v4.2). `user_id` é o DONO dos personagens
    (quem usou o comando ou o `jogador` indicado pelo mestre).
    """

    def __init__(
        self,
        characters: CharacterRepository,
        *,
        guild_id: int,
        user_id: int,
        owned: list[Character],
        channel_id: int,
        owner_label: str | None = None,
    ) -> None:
        super().__init__(timeout=EPHEMERAL_TIMEOUT)
        self.characters = characters
        self.guild_id = guild_id
        self.user_id = user_id
        self.channel_id = channel_id
        # `None` = o próprio usuário ("você"); senão, a menção do jogador alvo.
        self.owner_label = owner_label
        listed = [character for character in owned[:24] if character.id is not None]
        options = [
            discord.SelectOption(
                label=_short(f"{'⭐ ' if character.is_default else ''}{character.name}"),
                value=str(character.id),
            )
            for character in listed
        ]
        options.append(discord.SelectOption(label=NO_DEFAULT_LABEL, value=NO_DEFAULT_VALUE))
        self.names = {str(character.id): character.name for character in listed}
        select: discord.ui.Select[DefaultCharacterView] = discord.ui.Select(
            placeholder="Personagem principal…", options=options, min_values=1, max_values=1
        )
        select.callback = self._on_select  # type: ignore[method-assign]
        self.select = select
        self.add_item(select)

    async def on_error(
        self, interaction: Interaction, error: Exception, item: discord.ui.Item[Any], /
    ) -> None:
        await _report_error(interaction, error)

    async def _on_select(self, interaction: Interaction) -> None:
        value = self.select.values[0]
        mine = self.owner_label is None
        whom = "você" if mine else self.owner_label
        if value == NO_DEFAULT_VALUE:
            await self.characters.set_default(
                self.guild_id, self.user_id, None, channel_id=self.channel_id
            )
            text = (
                f"Sem personagem principal neste chat: quando {whom} tiver mais de um, o bot "
                "pergunta qual entra."
            )
        else:
            changed = await self.characters.set_default(
                self.guild_id, self.user_id, int(value), channel_id=self.channel_id
            )
            name = _escape(self.names.get(value, "?"))
            owner = "o seu personagem principal" if mine else f"o personagem principal de {whom}"
            text = (
                f"⭐ **{name}** é {owner} neste chat: entra na ordem sem pergunta."
                if changed
                else f"**{name}** já não está vinculado a {whom}."
            )
        self.stop()
        await interaction.response.edit_message(content=text, view=None)
        delete_original_later(interaction, EPHEMERAL_TTL)
