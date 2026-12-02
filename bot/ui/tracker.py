"""Serviço do painel da ordem de jogada: publicação, reposição (sticky), edição no lugar,
encerramento e o efeito das rolagens no painel.

Os métodos que alteram ou republicam o painel (`publish`, `refresh`, `close`) devem ser
chamados por quem já segura `coordinator.lock(channel_id)` (o callback do
`StickyCoordinator` já roda dentro do lock). A exceção é `handle_roll`, que pega o lock
sozinho: nunca chame segurando-o.
"""

import logging
import time
from typing import Final

import discord

from bot.domain.models import GameTable, Scene
from bot.domain.sticky import CHAR_THRESHOLD, MESSAGE_THRESHOLD, StickyCoordinator
from bot.domain.tracker_layout import render_tracker
from bot.domain.turn_order import RollEffect, apply_roll
from bot.repositories.base import CharacterRepository, SessionRepository, TableRepository
from bot.ui.views import (
    HINT_NO_CHARACTER,
    HINT_TTL,
    MSG_FULL,
    TRACKER_RECOGNITION_IDS,
    CharacterChoiceView,
    TrackerView,
    choice_prompt,
    delete_message_later,
    is_channel_gm,
    reply_ephemeral,
    spawn_background,
)

log = logging.getLogger(__name__)

_NO_PING: Final[discord.AllowedMentions] = discord.AllowedMentions.none()
# A iniciativa vai para os colchetes do painel e para uma coluna INTEGER do SQLite:
# valores absurdos (ex.: `1d6*999999`) são limitados a no máximo 7 caracteres.
MIN_CAPTURED_ROLL: Final[int] = -999_999
MAX_CAPTURED_ROLL: Final[int] = 9_999_999
# Efeitos que mudam a cena: salvar e atualizar o painel no lugar.
_MUTATING_EFFECTS: Final[frozenset[RollEffect]] = frozenset(
    {RollEffect.JOINED, RollEffect.UPDATED, RollEffect.REROLLED}
)


def clamp_roll(value: int) -> int:
    return max(MIN_CAPTURED_ROLL, min(MAX_CAPTURED_ROLL, value))


def everyone_mentions() -> discord.AllowedMentions:
    """Só a primeira postagem do `/ordem`: o `@everyone` do cabeçalho de coleta notifica."""
    return discord.AllowedMentions(everyone=True, users=False, roles=False, replied_user=False)


class SceneService:
    """Dependências compartilhadas por cogs e views (injetadas pelo `client`)."""

    def __init__(
        self,
        client: discord.Client,
        sessions: SessionRepository,
        characters: CharacterRepository,
        tables: TableRepository | None = None,
        *,
        message_threshold: int = MESSAGE_THRESHOLD,
        char_threshold: int = CHAR_THRESHOLD,
    ) -> None:
        self.client = client
        self.sessions = sessions
        self.characters = characters
        # Mesas por canal (v4.2). `None` = sem mesas (só ordem + permissão definem o mestre).
        self.tables = tables
        self.coordinator = StickyCoordinator(
            self._repost_from_sticky,
            message_threshold=message_threshold,
            char_threshold=char_threshold,
        )
        # Canais com ordem ativa, em memória, para o `on_message` não consultar o banco
        # a cada mensagem do servidor.
        self.active_channels: set[int] = set()
        # Dica do `/vincular` já mostrada: (canal, id da cena) → usuários. No máximo uma vez
        # por usuário em cada ordem; só em memória (reiniciar o bot zera).
        self._hinted: dict[tuple[int, int | None], set[int]] = {}

    async def get_table(self, channel_id: int) -> GameTable | None:
        """Mesa do canal (v4.2), ou `None` (sem mesa ou sem repositório de mesas)."""
        if self.tables is None:
            return None
        return await self.tables.get(channel_id)

    async def save_table(self, table: GameTable) -> GameTable:
        """Cria ou substitui a mesa do canal (v4.2)."""
        if self.tables is None:
            raise RuntimeError("SceneService sem repositório de mesas (TableRepository).")
        return await self.tables.save(table)

    async def is_channel_gm(
        self,
        channel_id: int,
        user_id: int,
        permissions: discord.Permissions,
        *,
        scene: Scene | None = None,
    ) -> bool:
        """"Mestre" do canal (v4.2): mestre da mesa, mestre da ordem ativa ou quem tem
        "Gerenciar Mensagens". Sem `scene`, carrega a ordem do canal."""
        if permissions.manage_messages:
            return True
        if scene is None:
            scene = await self.sessions.get_by_channel(channel_id)
        return is_channel_gm(await self.get_table(channel_id), scene, user_id, permissions)

    def _take_hint_slot(self, scene: Scene, user_id: int) -> bool:
        """`True` se a dica ainda não foi mostrada a `user_id` nesta ordem (e reserva)."""
        key = (scene.channel_id, scene.id)
        users = self._hinted.setdefault(key, set())
        if user_id in users:
            return False
        users.add(user_id)
        return True

    def _forget_hints(self, channel_id: int) -> None:
        for key in [key for key in self._hinted if key[0] == channel_id]:
            del self._hinted[key]

    async def load_active_channels(self) -> None:
        scenes = await self.sessions.list_all()
        self.active_channels = {scene.channel_id for scene in scenes}

    def make_view(self) -> TrackerView:
        return TrackerView(self)

    def is_tracker_message(self, message: discord.Message) -> bool:
        """Reconhece o painel pelo autor (o bot) e pelos `custom_id`, sem depender do id salvo.

        O painel encerrado não tem componentes: não é reconhecido (conta como mensagem comum
        e nunca é apagado nem repostado).
        """
        me = self.client.user
        if me is None or message.author.id != me.id:
            return False
        for component in message.components:
            for child in getattr(component, "children", ()):
                if getattr(child, "custom_id", None) in TRACKER_RECOGNITION_IDS:
                    return True
        return False

    def channel_for(self, scene: Scene) -> discord.PartialMessageable:
        return self.client.get_partial_messageable(scene.channel_id, guild_id=scene.guild_id)

    async def publish(
        self, scene: Scene, *, allowed_mentions: discord.AllowedMentions | None = None
    ) -> Scene:
        """Envia o painel novo no fim do canal, salva o novo id e apaga o antigo em segundo plano.

        O novo sai **antes** de o antigo sumir (a exclusão não atrasa a postagem). Por um
        instante os dois ficam no chat: o sticky reconhece os dois pelo `custom_id`, e um
        clique no antigo cai em "painel desatualizado" (o id salvo é o do novo).
        Sem `allowed_mentions`, não notifica ninguém (reposição do sticky).
        """
        started = time.perf_counter()
        channel = self.channel_for(scene)
        old_id = scene.tracker_message_id
        message = await channel.send(
            content=render_tracker(scene),
            view=self.make_view(),
            allowed_mentions=allowed_mentions if allowed_mentions is not None else _NO_PING,
        )
        sent_ms = (time.perf_counter() - started) * 1000
        scene.tracker_message_id = message.id
        saved = await self.sessions.save(scene)
        if old_id is not None and old_id != message.id:
            spawn_background(
                self._delete_old_panel(channel, old_id, scene.channel_id),
                f"apagar painel antigo {old_id}",
            )
        log.info(
            "Painel repostado no canal %s: envio %.0f ms, total %.0f ms.",
            scene.channel_id,
            sent_ms,
            (time.perf_counter() - started) * 1000,
        )
        return saved

    @staticmethod
    async def _delete_old_panel(
        channel: discord.PartialMessageable, message_id: int, channel_id: int
    ) -> None:
        started = time.perf_counter()
        try:
            await channel.get_partial_message(message_id).delete()
        except discord.NotFound:
            return
        except discord.HTTPException:
            log.warning(
                "Não consegui apagar o painel antigo %s no canal %s.",
                message_id,
                channel_id,
                exc_info=True,
            )
            return
        log.info(
            "Painel antigo %s apagado em %.0f ms.", message_id, (time.perf_counter() - started) * 1000
        )

    async def refresh(self, scene: Scene) -> Scene:
        """Atualiza o painel no lugar (sem notificar ninguém); se ele sumiu, publica um novo."""
        if scene.tracker_message_id is None:
            return await self.publish(scene)
        try:
            await self.channel_for(scene).get_partial_message(scene.tracker_message_id).edit(
                content=render_tracker(scene),
                embeds=[],  # painéis da v2 tinham embed: some na primeira edição
                view=self.make_view(),
                allowed_mentions=_NO_PING,
            )
        except discord.NotFound:
            return await self.publish(scene)
        return scene

    async def rename_character(self, guild_id: int, character_id: int, name: str) -> int:
        """Leva o novo nome do personagem às ordens abertas do servidor (v4.3). Pega os locks
        sozinho: nunca chame segurando um deles.

        Em toda ordem aberta de `guild_id`, toda linha com `character_id` passa a ter `name`;
        a ordem é salva e o painel é editado no lugar, sem notificar ninguém. Qualquer fase.
        NPCs e outros personagens não mudam, nem iniciativa, estado, posição ou vez.
        Falha num painel vai para o log e não impede as outras ordens. Devolve em quantas
        ordens mexeu.
        """
        changed = 0
        scenes = await self.sessions.list_all()
        for listed in scenes:
            if listed.guild_id != guild_id:
                continue
            if not any(p.character_id == character_id for p in listed.participants):
                continue
            async with self.coordinator.lock(listed.channel_id):
                # Recarrega dentro do lock: a ordem pode ter mudado desde o `list_all`.
                scene = await self.sessions.get_by_channel(listed.channel_id)
                if scene is None or scene.guild_id != guild_id:
                    continue
                rows = [p for p in scene.participants if p.character_id == character_id]
                if not rows:
                    continue
                for participant in rows:
                    participant.name = name
                scene = await self.sessions.save(scene)
                changed += 1
                try:
                    await self.refresh(scene)
                except Exception:
                    log.warning(
                        "Não consegui atualizar o painel do canal %s depois de renomear o "
                        "personagem %s.",
                        scene.channel_id,
                        character_id,
                        exc_info=True,
                    )
        return changed

    async def close(self, scene: Scene) -> None:
        """O `❌`: o painel vira histórico (`ENCERRADO ✅`, sem botões) e a cena sai do banco.

        Não apaga a mensagem. Se ela não existe mais, envia o texto encerrado como mensagem
        nova, sem botões. Quem chama faz `coordinator.discard` fora do lock.
        """
        content = render_tracker(scene, closed=True)
        channel = self.channel_for(scene)
        sent = False
        if scene.tracker_message_id is not None:
            try:
                await channel.get_partial_message(scene.tracker_message_id).edit(
                    content=content, embeds=[], view=None, allowed_mentions=_NO_PING
                )
                sent = True
            except discord.NotFound:
                pass
        if not sent:
            await channel.send(content=content, allowed_mentions=_NO_PING)
        if scene.id is not None:
            await self.sessions.delete(scene.id)
        self.active_channels.discard(scene.channel_id)
        self._forget_hints(scene.channel_id)

    async def handle_roll(
        self,
        *,
        channel_id: int,
        user_id: int,
        value: int,
        reply_to: discord.Message,
        interaction: discord.Interaction[discord.Client] | None = None,
    ) -> RollEffect:
        """Efeito de uma rolagem (já respondida) no painel do canal. Pega o lock sozinho.

        `reply_to` é a mensagem da rolagem (ou a resposta do `/rolar`): os avisos de lista
        cheia e o select de personagem respondem a ela. `interaction` (só no `/rolar`, já
        respondida): a dica do `/vincular` sai como follow-up efêmero em vez de resposta
        pública.
        """
        if channel_id not in self.active_channels:
            return RollEffect.NONE
        value = clamp_roll(value)
        show_hint = False
        async with self.coordinator.lock(channel_id):
            scene = await self.sessions.get_by_channel(channel_id)
            if scene is None:
                self.active_channels.discard(channel_id)
                return RollEffect.NONE
            # v4.2: o principal é o DESTE chat.
            characters = await self.characters.list_by_owner(
                scene.guild_id, user_id, channel_id=channel_id
            )
            effect = apply_roll(scene, user_id, value, characters)
            if effect in _MUTATING_EFFECTS:
                scene = await self.sessions.save(scene)
                await self.refresh(scene)
            elif effect == RollEffect.NO_CHARACTER:
                # Nunca para o mestre da ordem; no máximo uma vez por usuário em cada ordem.
                show_hint = user_id != scene.gm_user_id and self._take_hint_slot(scene, user_id)
        if show_hint:
            await self._send_hint(reply_to, interaction)
        elif effect == RollEffect.FULL:
            await reply_to.reply(MSG_FULL, mention_author=False, allowed_mentions=_NO_PING)
        elif effect == RollEffect.CHOOSE_CHARACTER:
            view = CharacterChoiceView(
                self,
                channel_id=channel_id,
                user_id=user_id,
                value=value,
                characters=characters,
            )
            view.message = await reply_to.reply(
                choice_prompt(user_id, value),
                view=view,
                mention_author=False,
                allowed_mentions=_NO_PING,
            )
        return effect

    @staticmethod
    async def _send_hint(
        reply_to: discord.Message, interaction: discord.Interaction[discord.Client] | None
    ) -> None:
        """Dica do `/vincular`: efêmera no `/rolar`; no chat, resposta pública que some sozinha.

        O Discord só permite mensagem "só para você" em resposta a comando ou botão.
        """
        try:
            if interaction is not None:
                await reply_ephemeral(interaction, HINT_NO_CHARACTER)
                return
            message = await reply_to.reply(
                HINT_NO_CHARACTER, mention_author=False, allowed_mentions=_NO_PING
            )
        except discord.HTTPException:
            log.warning("Não consegui mostrar a dica do /vincular.", exc_info=True)
            return
        delete_message_later(message, HINT_TTL)

    async def _repost_from_sticky(self, channel_id: int) -> None:
        """Callback do `StickyCoordinator` (já roda dentro do lock do canal)."""
        scene = await self.sessions.get_by_channel(channel_id)
        if scene is None:
            self.active_channels.discard(channel_id)
            return
        await self.publish(scene)
