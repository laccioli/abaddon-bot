"""Testes do limiar e da concorrência do sticky tracker (contrato 3.4)."""

from __future__ import annotations

import asyncio
from collections import defaultdict

import pytest

from bot.domain.sticky import (
    CHAR_THRESHOLD,
    MESSAGE_THRESHOLD,
    StickyCoordinator,
    StickyCounter,
)


class FakeRepost:
    """Callback falso: registra chamadas e mede quantas execuções estão ativas ao mesmo tempo."""

    def __init__(self, yields: int = 3, error: Exception | None = None) -> None:
        self.yields = yields
        self.error = error
        self.calls: list[int] = []
        self.active: dict[int, int] = defaultdict(int)
        self.max_active: dict[int, int] = defaultdict(int)
        self.total_active = 0
        self.max_total_active = 0

    async def __call__(self, channel_id: int) -> None:
        self.calls.append(channel_id)
        self.active[channel_id] += 1
        self.total_active += 1
        self.max_active[channel_id] = max(self.max_active[channel_id], self.active[channel_id])
        self.max_total_active = max(self.max_total_active, self.total_active)
        try:
            for _ in range(self.yields):
                await asyncio.sleep(0)
            if self.error is not None:
                raise self.error
        finally:
            self.active[channel_id] -= 1
            self.total_active -= 1


async def burst(coordinator: StickyCoordinator, channel_id: int, count: int, length: int = 1) -> list[bool]:
    return list(
        await asyncio.gather(*(coordinator.register_message(channel_id, length) for _ in range(count)))
    )


# --------------------------------------------------------------------------- #
# StickyCounter
# --------------------------------------------------------------------------- #


def test_default_thresholds() -> None:
    assert MESSAGE_THRESHOLD == 6
    assert CHAR_THRESHOLD == 500


def test_counter_starts_empty() -> None:
    counter = StickyCounter()
    assert counter.message_count == 0
    assert counter.char_count == 0
    assert counter.should_repost() is False


def test_counter_five_short_messages_do_not_trigger_sixth_does() -> None:
    counter = StickyCounter()
    for _ in range(5):
        assert counter.register(1) is False
    assert counter.should_repost() is False
    assert counter.register(1) is True
    assert counter.should_repost() is True


def test_counter_single_message_of_500_chars_triggers() -> None:
    counter = StickyCounter()
    assert counter.register(500) is True


def test_counter_single_message_of_499_chars_does_not_trigger() -> None:
    counter = StickyCounter()
    assert counter.register(499) is False


def test_counter_two_messages_of_250_chars_trigger_on_second() -> None:
    counter = StickyCounter()
    assert counter.register(250) is False
    assert counter.register(250) is True


def test_counter_empty_message_counts_as_message() -> None:
    counter = StickyCounter()
    for _ in range(5):
        assert counter.register(0) is False
    assert counter.message_count == 5
    assert counter.char_count == 0
    assert counter.register(0) is True


def test_counter_accumulates_counts() -> None:
    counter = StickyCounter()
    counter.register(10)
    counter.register(20)
    assert counter.message_count == 2
    assert counter.char_count == 30


def test_counter_register_does_not_reset_by_itself() -> None:
    counter = StickyCounter()
    for _ in range(8):
        counter.register(1)
    assert counter.message_count == 8
    assert counter.should_repost() is True


def test_counter_reset_clears_everything() -> None:
    counter = StickyCounter()
    counter.register(600)
    assert counter.should_repost() is True
    counter.reset()
    assert counter.message_count == 0
    assert counter.char_count == 0
    assert counter.should_repost() is False
    assert counter.register(1) is False


def test_counter_custom_message_threshold() -> None:
    counter = StickyCounter(message_threshold=2)
    assert counter.register(1) is False
    assert counter.register(1) is True


def test_counter_custom_char_threshold() -> None:
    counter = StickyCounter(char_threshold=10)
    assert counter.register(9) is False
    assert counter.register(1) is True


def test_counter_custom_thresholds_of_one() -> None:
    assert StickyCounter(message_threshold=1).register(0) is True
    assert StickyCounter(char_threshold=1).register(1) is True


@pytest.mark.parametrize("value", [0, -1, -100])
def test_counter_invalid_message_threshold_raises(value: int) -> None:
    with pytest.raises(ValueError):
        StickyCounter(message_threshold=value)


@pytest.mark.parametrize("value", [0, -1, -100])
def test_counter_invalid_char_threshold_raises(value: int) -> None:
    with pytest.raises(ValueError):
        StickyCounter(char_threshold=value)


def test_counter_negative_length_raises() -> None:
    counter = StickyCounter()
    with pytest.raises(ValueError):
        counter.register(-1)


# --------------------------------------------------------------------------- #
# StickyCoordinator: acesso por canal
# --------------------------------------------------------------------------- #


async def test_counter_and_lock_return_same_object_per_channel() -> None:
    coordinator = StickyCoordinator(FakeRepost())
    assert coordinator.counter(1) is coordinator.counter(1)
    assert coordinator.lock(1) is coordinator.lock(1)
    assert isinstance(coordinator.lock(1), asyncio.Lock)
    assert isinstance(coordinator.counter(1), StickyCounter)


async def test_counter_and_lock_differ_between_channels() -> None:
    coordinator = StickyCoordinator(FakeRepost())
    assert coordinator.counter(1) is not coordinator.counter(2)
    assert coordinator.lock(1) is not coordinator.lock(2)


# --------------------------------------------------------------------------- #
# StickyCoordinator: garantias de concorrência
# --------------------------------------------------------------------------- #


async def test_six_simultaneous_messages_repost_exactly_once() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    results = await burst(coordinator, 10, 6)
    assert repost.calls == [10]
    assert results.count(True) == 1
    assert results.count(False) == 5
    assert repost.max_active[10] == 1
    assert coordinator.counter(10).message_count == 0


async def test_twelve_simultaneous_messages_repost_twice_never_overlapping() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    results = await burst(coordinator, 10, 12)
    assert repost.calls == [10, 10]
    assert results.count(True) == 2
    assert repost.max_active[10] == 1
    assert coordinator.counter(10).message_count == 0


async def test_five_simultaneous_messages_do_not_repost() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    results = await burst(coordinator, 10, 5)
    assert repost.calls == []
    assert results == [False] * 5
    assert coordinator.counter(10).message_count == 5


async def test_sequential_messages_repost_every_threshold() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    outcomes = [await coordinator.register_message(1, 1) for _ in range(12)]
    assert [i for i, flag in enumerate(outcomes) if flag] == [5, 11]
    assert repost.calls == [1, 1]


async def test_char_threshold_triggers_repost() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    assert await coordinator.register_message(1, 499) is False
    assert await coordinator.register_message(1, 1) is True
    assert repost.calls == [1]


async def test_custom_thresholds_are_used() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost, message_threshold=2, char_threshold=1000)
    assert await coordinator.register_message(1, 1) is False
    assert await coordinator.register_message(1, 1) is True
    assert repost.calls == [1]


async def test_counter_is_reset_after_repost() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    await burst(coordinator, 1, 6)
    counter = coordinator.counter(1)
    assert counter.message_count == 0
    assert counter.char_count == 0


async def test_message_during_lock_held_with_mark_reposted_does_not_repost() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost, message_threshold=1)
    async with coordinator.lock(1):
        task = asyncio.create_task(coordinator.register_message(1, 1))
        await asyncio.sleep(0)  # a tarefa atinge o limiar e fica esperando o lock
        assert not task.done()
        coordinator.mark_reposted(1)  # quem segura o lock repostou por conta própria
    assert await task is False
    assert repost.calls == []
    assert coordinator.counter(1).message_count == 0


async def test_burst_during_lock_held_with_mark_reposted_does_not_repost() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    async with coordinator.lock(1):
        tasks = [asyncio.create_task(coordinator.register_message(1, 1)) for _ in range(6)]
        await asyncio.sleep(0)
        coordinator.mark_reposted(1)
    results = await asyncio.gather(*tasks)
    assert results == [False] * 6
    assert repost.calls == []


async def test_message_waiting_for_lock_reposts_when_nobody_reposted() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost, message_threshold=1)
    async with coordinator.lock(1):
        task = asyncio.create_task(coordinator.register_message(1, 1))
        await asyncio.sleep(0)
        assert repost.calls == []
    assert await task is True
    assert repost.calls == [1]


# --------------------------------------------------------------------------- #
# StickyCoordinator: mark_reposted, force_repost, discard
# --------------------------------------------------------------------------- #


async def test_mark_reposted_resets_counter_without_calling_callback() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    for _ in range(3):
        await coordinator.register_message(1, 10)
    assert coordinator.counter(1).message_count == 3
    coordinator.mark_reposted(1)
    assert coordinator.counter(1).message_count == 0
    assert coordinator.counter(1).char_count == 0
    assert repost.calls == []


async def test_force_repost_calls_callback_and_resets_counter() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    for _ in range(3):
        await coordinator.register_message(1, 10)
    await coordinator.force_repost(1)
    assert repost.calls == [1]
    assert coordinator.counter(1).message_count == 0
    assert coordinator.counter(1).char_count == 0


async def test_force_repost_waits_for_lock() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    async with coordinator.lock(1):
        task = asyncio.create_task(coordinator.force_repost(1))
        for _ in range(3):
            await asyncio.sleep(0)
        assert repost.calls == []
        assert not task.done()
    await task
    assert repost.calls == [1]


async def test_force_repost_is_serialized_with_threshold_repost() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    await asyncio.gather(
        coordinator.force_repost(1),
        *(coordinator.register_message(1, 1) for _ in range(6)),
        coordinator.force_repost(1),
    )
    assert repost.max_active[1] == 1
    assert len(repost.calls) >= 2


async def test_channels_are_independent() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    await asyncio.gather(burst(coordinator, 1, 6), burst(coordinator, 2, 6))
    assert sorted(repost.calls) == [1, 2]
    assert repost.max_active[1] == 1
    assert repost.max_active[2] == 1
    # canais diferentes podem repostar ao mesmo tempo (locks separados)
    assert repost.max_total_active == 2


async def test_counters_are_independent_between_channels() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost)
    await burst(coordinator, 1, 5)
    await burst(coordinator, 2, 3)
    assert coordinator.counter(1).message_count == 5
    assert coordinator.counter(2).message_count == 3
    assert repost.calls == []


async def test_busy_lock_in_one_channel_does_not_block_another() -> None:
    repost = FakeRepost()
    coordinator = StickyCoordinator(repost, message_threshold=1)
    async with coordinator.lock(1):
        assert await coordinator.register_message(2, 1) is True
    assert repost.calls == [2]


async def test_discard_forgets_channel_state() -> None:
    coordinator = StickyCoordinator(FakeRepost())
    old_counter = coordinator.counter(1)
    old_lock = coordinator.lock(1)
    old_counter.register(5)
    coordinator.discard(1)
    assert coordinator.counter(1) is not old_counter
    assert coordinator.lock(1) is not old_lock
    assert coordinator.counter(1).message_count == 0


async def test_discard_unknown_channel_is_noop() -> None:
    coordinator = StickyCoordinator(FakeRepost())
    coordinator.discard(999)


async def test_discard_does_not_affect_other_channels() -> None:
    coordinator = StickyCoordinator(FakeRepost())
    other = coordinator.counter(2)
    other.register(1)
    coordinator.discard(1)
    assert coordinator.counter(2) is other
    assert other.message_count == 1


# --------------------------------------------------------------------------- #
# StickyCoordinator: exceção no callback
# --------------------------------------------------------------------------- #


async def test_callback_error_propagates_releases_lock_and_keeps_counter_reset() -> None:
    repost = FakeRepost(error=RuntimeError("falha ao repostar"))
    coordinator = StickyCoordinator(repost, message_threshold=1)
    with pytest.raises(RuntimeError, match="falha ao repostar"):
        await coordinator.register_message(1, 1)
    assert not coordinator.lock(1).locked()
    assert coordinator.counter(1).message_count == 0
    assert coordinator.counter(1).char_count == 0


async def test_force_repost_error_propagates_and_releases_lock() -> None:
    repost = FakeRepost(error=ValueError("boom"))
    coordinator = StickyCoordinator(repost)
    coordinator.counter(1).register(5)
    with pytest.raises(ValueError, match="boom"):
        await coordinator.force_repost(1)
    assert not coordinator.lock(1).locked()
    assert coordinator.counter(1).message_count == 0


async def test_coordinator_works_again_after_callback_error() -> None:
    repost = FakeRepost(error=RuntimeError("x"))
    coordinator = StickyCoordinator(repost, message_threshold=1)
    with pytest.raises(RuntimeError):
        await coordinator.register_message(1, 1)
    repost.error = None
    assert await coordinator.register_message(1, 1) is True
    assert repost.calls == [1, 1]
