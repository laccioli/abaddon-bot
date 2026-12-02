"""Contagem de mensagens do *sticky tracker* e coordenação das reposições por canal."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Final

MESSAGE_THRESHOLD: Final[int] = 6
CHAR_THRESHOLD: Final[int] = 500

RepostCallback = Callable[[int], Awaitable[None]]  # recebe channel_id


class StickyCounter:
    """Acumula mensagens e caracteres desde a última reposição do painel."""

    def __init__(
        self, message_threshold: int = MESSAGE_THRESHOLD, char_threshold: int = CHAR_THRESHOLD
    ) -> None:
        if message_threshold < 1 or char_threshold < 1:
            raise ValueError("Os limiares do sticky tracker devem ser maiores ou iguais a 1.")
        self._message_threshold = message_threshold
        self._char_threshold = char_threshold
        self._message_count = 0
        self._char_count = 0

    @property
    def message_count(self) -> int:
        return self._message_count

    @property
    def char_count(self) -> int:
        return self._char_count

    def register(self, content_length: int) -> bool:
        """Soma 1 mensagem e `content_length` caracteres; devolve `should_repost()`."""
        if content_length < 0:
            raise ValueError("O tamanho da mensagem não pode ser negativo.")
        self._message_count += 1
        self._char_count += content_length
        return self.should_repost()

    def should_repost(self) -> bool:
        return (
            self._message_count >= self._message_threshold
            or self._char_count >= self._char_threshold
        )

    def reset(self) -> None:
        self._message_count = 0
        self._char_count = 0


class StickyCoordinator:
    """Um contador, um lock e uma "época" por canal, criados sob demanda.

    A época é incrementada a cada reposição; quem atingiu o limiar e encontra a época
    diferente ao conseguir o lock sabe que outra reposição já aconteceu e desiste.
    """

    def __init__(
        self,
        repost: RepostCallback,
        *,
        message_threshold: int = MESSAGE_THRESHOLD,
        char_threshold: int = CHAR_THRESHOLD,
    ) -> None:
        # Valida os limiares já no construtor (mesma regra do StickyCounter).
        StickyCounter(message_threshold, char_threshold)
        self._repost = repost
        self._message_threshold = message_threshold
        self._char_threshold = char_threshold
        self._counters: dict[int, StickyCounter] = {}
        self._locks: dict[int, asyncio.Lock] = {}
        self._epochs: dict[int, int] = {}

    def counter(self, channel_id: int) -> StickyCounter:
        counter = self._counters.get(channel_id)
        if counter is None:
            counter = StickyCounter(self._message_threshold, self._char_threshold)
            self._counters[channel_id] = counter
        return counter

    def lock(self, channel_id: int) -> asyncio.Lock:
        lock = self._locks.get(channel_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[channel_id] = lock
        return lock

    async def register_message(self, channel_id: int, content_length: int) -> bool:
        """Registra uma mensagem; reposta o painel (no máximo uma vez por limiar) se preciso."""
        counter = self.counter(channel_id)
        if not counter.register(content_length):
            return False
        # Zera de forma síncrona, sem nenhum `await` desde o registro.
        counter.reset()
        epoch = self._epochs.get(channel_id, 0)
        async with self.lock(channel_id):
            if self._epochs.get(channel_id, 0) != epoch:
                return False  # outra reposição começou enquanto esperávamos o lock
            self._epochs[channel_id] = epoch + 1
            await self._repost(channel_id)
            return True

    async def force_repost(self, channel_id: int) -> None:
        async with self.lock(channel_id):
            self.mark_reposted(channel_id)
            await self._repost(channel_id)

    def mark_reposted(self, channel_id: int) -> None:
        """Para quem já segura o lock e vai repostar por conta própria."""
        self.counter(channel_id).reset()
        self._epochs[channel_id] = self._epochs.get(channel_id, 0) + 1

    def discard(self, channel_id: int) -> None:
        self._counters.pop(channel_id, None)
        self._locks.pop(channel_id, None)
        self._epochs.pop(channel_id, None)
