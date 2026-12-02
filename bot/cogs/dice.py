"""Rolagem no chat (sintaxe do Rollem) e o comando `/rolar`, com resposta em texto puro.

A resposta é sempre a mesma, com ou sem ordem no canal, e destaca a mensagem para quem rolou
(menção pela própria resposta, sem `@` no texto). Depois de responder, com ordem ativa no
canal, a rolagem pode mexer no painel conforme `apply_roll` (coleta de iniciativas e
`/rerolar`). Depois do `▶️`, rolagens comuns não mudam nada; com a entrada reaberta (`➕`),
só quem ainda não está na ordem entra. Quem rola sem personagem vinculado com a entrada aberta
recebe a dica do `/vincular` (v4.2).
"""

import logging
import time
from typing import Final

import discord
from discord import app_commands
from discord.ext import commands

from bot.domain.dice import (
    DiceParseError,
    RollOutcome,
    capture_value,
    format_outcome,
    parse_roll,
    roll,
)
from bot.domain.turn_order import RollEffect
from bot.ui.tracker import SceneService
from bot.ui.views import reply_ephemeral

log = logging.getLogger(__name__)

Interaction = discord.Interaction[discord.Client]

_ERROR_LIMIT: Final[int] = 300
_EXPRESSION_LIMIT: Final[int] = 300
# Erros de rolagem e `/rolar`: não notificam ninguém (o texto ecoa o que o jogador digitou).
_NO_MENTIONS: Final[discord.AllowedMentions] = discord.AllowedMentions.none()
MSG_NOT_A_ROLL: Final[str] = (
    "❌ Isso não é uma rolagem. Exemplos: `1d20+5`, `4d6kh3`, `2#d20`, `3d10>=7`, "
    "`1d20 ataque`."
)


def roll_reply_mentions() -> discord.AllowedMentions:
    """Menções da resposta de rolagem: só o autor, pela própria resposta (destaque amarelo).

    O comentário ecoado nunca dispara `@everyone`, cargos nem menções a outras pessoas.
    """
    return discord.AllowedMentions(everyone=False, users=False, roles=False, replied_user=True)


def error_text(error: DiceParseError) -> str:
    """`❌ {mensagem}` em uma linha."""
    flat = " ".join(str(error).split())
    if len(flat) > _ERROR_LIMIT:
        flat = flat[: _ERROR_LIMIT - 1] + "…"
    return f"❌ {flat}"


def evaluate(text: str, *, require_dice: bool) -> RollOutcome | None:
    """`None` = não é rolagem. Erros de limite (e divisão por zero) sobem como `DiceParseError`."""
    request = parse_roll(text, require_dice=require_dice)
    if request is None:
        return None
    return roll(request)


class DiceCog(commands.Cog):
    def __init__(self, service: SceneService) -> None:
        self.service = service

    async def cog_app_command_error(
        self, interaction: Interaction, error: app_commands.AppCommandError
    ) -> None:
        log.exception("Erro no comando /rolar.", exc_info=error)
        try:
            await reply_ephemeral(interaction, "⚠️ Algo deu errado ao rolar. Tente de novo.")
        except discord.HTTPException:
            log.warning("Não consegui avisar o usuário sobre o erro.", exc_info=True)

    async def apply_to_panel(
        self,
        outcome: RollOutcome,
        *,
        channel_id: int,
        user_id: int,
        reply_to: discord.Message,
        interaction: Interaction | None = None,
    ) -> RollEffect:
        """Efeito da rolagem no painel (matemática pura, como `&2+2`, nunca conta).

        `interaction` só no `/rolar`: a dica do `/vincular` sai efêmera.
        """
        value = capture_value(outcome)
        if value is None:
            return RollEffect.NONE
        return await self.service.handle_roll(
            channel_id=channel_id,
            user_id=user_id,
            value=value,
            reply_to=reply_to,
            interaction=interaction,
        )

    # ----------------------------------------------------------------------- rolagem no chat

    @commands.Cog.listener("on_message")
    async def on_dice_message(self, message: discord.Message) -> None:
        """Mensagem que começa com uma expressão de dados vira rolagem (sem slash command)."""
        started = time.perf_counter()
        try:
            if message.author.bot or message.guild is None:
                return
            try:
                outcome = evaluate(message.content, require_dice=True)
            except DiceParseError as error:
                await message.reply(
                    error_text(error), mention_author=False, allowed_mentions=_NO_MENTIONS
                )
                return
            if outcome is None:
                return
            await message.reply(
                format_outcome(outcome),
                mention_author=True,
                allowed_mentions=roll_reply_mentions(),
            )
            replied_ms = (time.perf_counter() - started) * 1000
            log.info(
                "Rolagem respondida em %.0f ms (mensagem %s, canal %s).",
                replied_ms,
                message.id,
                message.channel.id,
            )
            effect = await self.apply_to_panel(
                outcome,
                channel_id=message.channel.id,
                user_id=message.author.id,
                reply_to=message,
            )
            if effect != RollEffect.NONE:
                log.info(
                    "Efeito da rolagem no painel (%s) concluído em %.0f ms desde a mensagem.",
                    effect.value,
                    (time.perf_counter() - started) * 1000,
                )
        except Exception:
            # Nunca derruba o bot nem atrapalha o listener do sticky tracker.
            log.exception("Erro na rolagem no chat (mensagem %s).", message.id)

    # ----------------------------------------------------------------------- /rolar

    @app_commands.command(
        name="rolar", description="Rola dados (ex.: 1d20+5, 4d6kh3, 2#d20, 3d10>=7, 1d20 ataque)."
    )
    @app_commands.describe(expressao="Expressão de dados, com comentário opcional no fim")
    @app_commands.guild_only()
    async def roll_command(
        self,
        interaction: Interaction,
        expressao: app_commands.Range[str, 1, _EXPRESSION_LIMIT],
    ) -> None:
        channel_id = interaction.channel_id
        if interaction.guild_id is None or channel_id is None:
            await reply_ephemeral(interaction, "Este comando só funciona em servidor.")
            return
        try:
            outcome = evaluate(expressao, require_dice=False)
        except DiceParseError as error:
            await reply_ephemeral(interaction, error_text(error))
            return
        if outcome is None:
            await reply_ephemeral(interaction, MSG_NOT_A_ROLL)
            return
        await interaction.response.send_message(
            format_outcome(outcome), allowed_mentions=_NO_MENTIONS
        )
        if channel_id not in self.service.active_channels or capture_value(outcome) is None:
            return
        # O select de personagem / aviso de lista cheia responde à mensagem do `/rolar`.
        reply_to = await interaction.original_response()
        await self.apply_to_panel(
            outcome,
            channel_id=channel_id,
            user_id=interaction.user.id,
            reply_to=reply_to,
            interaction=interaction,
        )
