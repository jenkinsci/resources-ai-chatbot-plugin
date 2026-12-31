"""Unit tests for LlamaCppProvider.generate_stream with a fake llama model."""

import asyncio
import gc
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import groupby
from typing import Optional

import pytest

from api.models import llama_cpp_provider as lcp

TIMEOUT = 5


# pylint: disable=protected-access
class TrackedLock(lcp._FairLock):
    """The provider's lock, signalling when someone starts waiting for it."""

    def __init__(self):
        super().__init__()
        self.acquire_called = threading.Event()

    def acquire(self, stuck_after=None, first_token_after=None):
        """Wait for the lock, flagging that a waiter showed up."""
        self.acquire_called.set()
        return super().acquire(stuck_after, first_token_after)


@dataclass
class Pause:
    """Makes every token step wait until the test lets it go."""

    entered: threading.Event = field(default_factory=threading.Event)
    go: threading.Event = field(default_factory=threading.Event)


@dataclass
class FakeLlama:  # pylint: disable=too-many-instance-attributes
    """Mimics llama-cpp-python: stream=True returns a lazy generator."""

    lock: TrackedLock
    tokens: int = 3
    fail_at: Optional[int] = None
    pause: Optional[Pause] = None
    create_pause: Optional[Pause] = None
    allowed: Optional[threading.Semaphore] = None
    step_delay: float = 0.0
    close_fails: bool = False
    calls: list = field(default_factory=list)
    created_on: Optional[int] = None
    steps: list = field(default_factory=list)
    produced: int = 0
    closed: bool = False

    def __call__(self, prompt, stream=False, **_kwargs):
        self.calls.append(prompt)
        assert stream, "the provider always streams"

        self.created_on = threading.get_ident()
        if self.create_pause:
            self.create_pause.entered.set()
            if not self.create_pause.go.wait(TIMEOUT):
                raise TimeoutError("create was never released")

        def gen():
            try:
                for i in range(self.tokens):
                    if self.allowed and not self.allowed.acquire(timeout=TIMEOUT):
                        raise TimeoutError("step was never allowed")
                    time.sleep(self.step_delay)
                    if self.pause:
                        self.pause.entered.set()
                        if not self.pause.go.wait(TIMEOUT):
                            raise TimeoutError("step was never released")
                    self.steps.append(
                        (prompt, threading.get_ident(), self.lock.locked())
                    )
                    if self.fail_at == i:
                        raise RuntimeError("boom")
                    self.produced += 1
                    yield {"choices": [{"text": f"t{i} "}]}
            finally:
                self.closed = True

        if self.close_fails:
            return FailingClose(gen())
        return gen()


class FailingClose:
    """A stream whose close() raises after closing the generator."""

    def __init__(self, gen):
        self._gen = gen

    def __iter__(self):
        return self

    def __next__(self):
        return next(self._gen)

    def close(self):
        """Close the generator, then fail."""
        self._gen.close()
        raise RuntimeError("close failed")


@pytest.fixture(name="provider")
def provider_fixture(monkeypatch):
    """Provider with real locks and the llama import check bypassed."""
    monkeypatch.setattr(lcp, "LLAMA_CPP_AVAILABLE", True)
    instance = object.__new__(lcp.LlamaCppProvider)
    instance.lock = TrackedLock()
    instance.lock_timeout = TIMEOUT
    instance.first_token_timeout = TIMEOUT
    instance._stream_executor = ThreadPoolExecutor(max_workers=1)
    instance._closed = False
    yield instance
    instance._stream_executor.shutdown(wait=True)


async def _collect(provider, prompt="p"):
    """Drain generate_stream into a list."""
    return [token async for token in provider.generate_stream(prompt, 10)]


async def _collect_with_status(provider, prompt="p"):
    """Drain generate_stream_with_status into a list."""
    return [item async for item in provider.generate_stream_with_status(prompt, 10)]


async def _wait_for(condition):
    """Poll until condition() is true, failing after TIMEOUT seconds."""
    for _ in range(TIMEOUT * 200):
        if condition():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("condition was never met")


def _is_idle(provider):
    return not provider.lock.locked()


def test_stream_runs_off_the_event_loop_and_under_the_lock(provider):
    """Tokens are pulled in another thread while the lock is held."""
    provider.llm = FakeLlama(provider.lock)

    tokens = asyncio.run(_collect(provider))

    assert tokens == ["t0 ", "t1 ", "t2 "]
    assert all(thread != threading.get_ident() for _, thread, _ in provider.llm.steps)
    assert all(held for _, _, held in provider.llm.steps)
    assert provider.llm.closed
    assert _is_idle(provider)


def test_stream_is_created_off_the_event_loop(provider):
    """Creating the stream runs in another thread too, not just its steps."""
    provider.llm = FakeLlama(provider.lock)

    asyncio.run(_collect(provider))

    assert provider.llm.created_on is not None
    assert provider.llm.created_on != threading.get_ident()


def test_cancel_while_creating_the_stream_closes_it_later(provider):
    """A stream created after cancellation is closed and the lock freed."""
    create_pause = Pause()
    provider.llm = FakeLlama(provider.lock, create_pause=create_pause)

    async def main():
        task = asyncio.create_task(_collect(provider))
        await _wait_for(create_pause.entered.is_set)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        held_after_cancel = provider.lock.locked()
        create_pause.go.set()
        await _wait_for(lambda: _is_idle(provider))
        return held_after_cancel

    assert asyncio.run(main()) is True
    assert provider.llm.produced == 0


def test_event_loop_runs_while_a_token_is_generated(provider):
    """A step only finishes if the loop is free to release it."""
    pause = Pause()
    provider.llm = FakeLlama(provider.lock, tokens=1, pause=pause)

    async def main():
        task = asyncio.create_task(_collect(provider))
        await _wait_for(pause.entered.is_set)
        pause.go.set()
        return await task

    assert asyncio.run(main()) == ["t0 "]


def test_concurrent_streams_do_not_interleave(provider):
    """Each stream gets the model to itself until it is done."""
    provider.llm = FakeLlama(provider.lock)

    async def main():
        return await asyncio.gather(*(_collect(provider, p) for p in "abc"))

    results = asyncio.run(main())

    assert results == [["t0 ", "t1 ", "t2 "]] * 3
    order = [prompt for prompt, _, _ in provider.llm.steps]
    assert len([prompt for prompt, _ in groupby(order)]) == 3
    assert _is_idle(provider)


def test_waiting_streams_do_not_starve_the_default_executor(provider):
    """Queued streams must not take the threads the running stream needs."""
    provider.llm = FakeLlama(provider.lock)

    async def main():
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        streams = asyncio.gather(*(_collect(provider, p) for p in "abc"))
        return await asyncio.wait_for(streams, TIMEOUT)

    assert asyncio.run(main()) == [["t0 ", "t1 ", "t2 "]] * 3


def test_stream_keeps_going_while_generate_waits_in_the_default_executor(provider):
    """A generate() call stuck on the lock must not block the stream's steps."""
    pause = Pause()
    provider.llm = FakeLlama(provider.lock, pause=pause)

    async def main():
        loop = asyncio.get_running_loop()
        loop.set_default_executor(ThreadPoolExecutor(max_workers=1))
        stream = asyncio.create_task(_collect(provider))
        await _wait_for(pause.entered.is_set)
        provider.lock.acquire_called.clear()
        sync = asyncio.ensure_future(asyncio.to_thread(provider.generate, "q", 5))
        await _wait_for(provider.lock.acquire_called.is_set)
        pause.go.set()
        tokens = await asyncio.wait_for(stream, TIMEOUT)
        return tokens, await asyncio.wait_for(sync, TIMEOUT)

    assert asyncio.run(main()) == (["t0 ", "t1 ", "t2 "], "t0 t1 t2")
    assert _is_idle(provider)


def test_stream_waits_for_a_blocking_generate_call(provider):
    """A stream started while generate() holds the lock runs after it."""
    provider.llm = FakeLlama(provider.lock)

    async def main():
        provider.lock.acquire()
        provider.lock.acquire_called.clear()
        try:
            task = asyncio.create_task(_collect(provider))
            await _wait_for(provider.lock.acquire_called.is_set)
            assert not task.done()
        finally:
            provider.lock.release()
        return await asyncio.wait_for(task, TIMEOUT)

    assert asyncio.run(main()) == ["t0 ", "t1 ", "t2 "]
    assert _is_idle(provider)


def test_error_mid_stream_returns_fallback_and_frees_lock(provider):
    """A failure mid-stream yields the fallback with ok=False and frees the lock."""
    provider.llm = FakeLlama(provider.lock, fail_at=1)

    items = asyncio.run(_collect_with_status(provider))

    assert items == [("t0 ", True), ("Sorry, an unexpected error occurred.", False)]
    assert _is_idle(provider)


def test_error_before_first_token_returns_fallback_and_frees_lock(provider):
    """A failure before any token yields fallback with ok=False and frees the lock."""
    provider.llm = FakeLlama(provider.lock, fail_at=0)

    items = asyncio.run(_collect_with_status(provider))

    assert items == [("Sorry, an unexpected error occurred.", False)]
    assert _is_idle(provider)


def test_client_leaving_early_stops_generation_and_frees_lock(provider):
    """Closing the stream stops generation after the current token."""
    allowed = threading.Semaphore(1)
    provider.llm = FakeLlama(provider.lock, tokens=5, allowed=allowed)

    async def main():
        stream = provider.generate_stream("p", 10)
        first = await anext(stream)
        await stream.aclose()
        allowed.release()
        await _wait_for(lambda: _is_idle(provider))
        return first

    assert asyncio.run(main()) == "t0 "
    assert provider.llm.produced == 2
    assert provider.llm.closed


def test_slow_reader_does_not_hold_the_lock(provider):
    """The lock is free once generation ends, even if nobody has read the tokens."""
    provider.llm = FakeLlama(provider.lock)

    async def main():
        stream = provider.generate_stream("p", 10)
        first = await anext(stream)
        await _wait_for(lambda: provider.llm.closed and _is_idle(provider))
        assert await asyncio.wait_for(
            asyncio.to_thread(provider.generate, "q", 5), TIMEOUT
        ) == "t0 t1 t2"
        return [first] + [token async for token in stream]

    assert asyncio.run(main()) == ["t0 ", "t1 ", "t2 "]


def test_stream_gives_up_when_the_lock_stays_busy(provider):
    """A stream that cannot get the lock in time fails without taking it."""
    provider.llm = FakeLlama(provider.lock)
    provider.lock_timeout = 0.2
    provider.first_token_timeout = 0.2

    async def main():
        provider.lock.acquire()
        try:
            with pytest.raises(RuntimeError, match="busy"):
                await _collect(provider)
            assert provider.lock.locked()
        finally:
            provider.lock.release()
        return await asyncio.wait_for(_collect(provider), TIMEOUT)

    assert asyncio.run(main()) == ["t0 ", "t1 ", "t2 "]
    assert provider.llm.produced == 3


def test_generate_gives_up_when_the_lock_stays_busy(provider):
    """generate() raises instead of blocking forever on a held lock."""
    provider.llm = FakeLlama(provider.lock)
    provider.lock_timeout = 0.2
    provider.first_token_timeout = 0.2
    provider.lock.acquire()
    try:
        with pytest.raises(RuntimeError, match="busy"):
            provider.generate("q", 5)
    finally:
        provider.lock.release()
    assert provider.generate("q", 5) == "t0 t1 t2"


def test_stream_queued_behind_a_stuck_stream_times_out(provider):
    """A stream waiting for the worker gives up, and never runs later."""
    pause = Pause()
    provider.llm = FakeLlama(provider.lock, pause=pause)

    async def main():
        stuck = asyncio.create_task(_collect(provider, "a"))
        await _wait_for(pause.entered.is_set)
        provider.lock_timeout = 0.2
        provider.first_token_timeout = 0.2
        with pytest.raises(RuntimeError, match="busy"):
            await _collect(provider, "b")
        pause.go.set()
        tokens = await asyncio.wait_for(stuck, TIMEOUT)
        await _wait_for(lambda: _is_idle(provider))
        return tokens

    assert asyncio.run(main()) == ["t0 ", "t1 ", "t2 "]
    provider._stream_executor.submit(lambda: None).result(TIMEOUT)
    assert {prompt for prompt, _, _ in provider.llm.steps} == {"a"}


def test_cancel_while_waiting_for_lock_releases_it_later(provider):
    """A request cancelled while queued does not keep the lock."""
    provider.llm = FakeLlama(provider.lock)

    async def main():
        provider.lock.acquire()
        provider.lock.acquire_called.clear()
        try:
            task = asyncio.create_task(_collect(provider))
            await _wait_for(provider.lock.acquire_called.is_set)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        finally:
            provider.lock.release()
        await _wait_for(lambda: _is_idle(provider))
        return await asyncio.wait_for(_collect(provider), TIMEOUT)

    assert asyncio.run(main()) == ["t0 ", "t1 ", "t2 "]
    assert provider.llm.produced == 3


def test_cancel_mid_step_keeps_lock_until_the_step_returns(provider):
    """The lock stays held while a cancelled step is still running."""
    pause = Pause()
    provider.llm = FakeLlama(provider.lock, pause=pause)

    async def main():
        task = asyncio.create_task(_collect(provider))
        await _wait_for(pause.entered.is_set)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        held_after_cancel = provider.lock.locked()
        pause.go.set()
        await _wait_for(lambda: _is_idle(provider))
        return held_after_cancel

    assert asyncio.run(main()) is True
    assert provider.llm.produced == 1
    assert provider.llm.closed


def test_step_failing_after_cancel_is_not_left_unretrieved(provider):
    """An error from a step that finishes after cancellation gets handled."""
    pause = Pause()
    provider.llm = FakeLlama(provider.lock, fail_at=0, pause=pause)
    unhandled = []

    async def main():
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda _loop, context: unhandled.append(context))
        task = asyncio.create_task(_collect(provider))
        await _wait_for(pause.entered.is_set)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        pause.go.set()
        await _wait_for(lambda: _is_idle(provider))
        gc.collect()
        await asyncio.sleep(0)

    asyncio.run(main())

    assert not unhandled
    assert provider.llm.closed


class _NoThreadExecutor(ThreadPoolExecutor):
    """Queues work but fails to start a worker, like "can't start new thread"."""

    def _adjust_thread_count(self):
        raise RuntimeError("can't start new thread")


@pytest.mark.skipif(
    not hasattr(ThreadPoolExecutor, "_adjust_thread_count"),
    reason="needs CPython's ThreadPoolExecutor internals",
)
def test_worker_start_failure_does_not_leave_a_queued_acquire(provider):
    """A failed thread start falls back, and the next stream still works."""
    provider.llm = FakeLlama(provider.lock)
    provider._stream_executor = _NoThreadExecutor(max_workers=1)

    async def main():
        first = await _collect_with_status(provider)
        second = await asyncio.wait_for(_collect(provider), TIMEOUT)
        return first, second

    first, second = asyncio.run(main())

    assert first == [("Sorry, an unexpected error occurred.", False)]
    assert second == ["t0 ", "t1 ", "t2 "]
    assert _is_idle(provider)


def test_queue_of_healthy_requests_longer_than_the_timeout_does_not_fail(provider):
    """Waiting behind requests that make progress never times out."""
    provider.llm = FakeLlama(provider.lock, step_delay=0.05)
    provider.lock_timeout = 0.3

    async def main():
        return await asyncio.wait_for(
            asyncio.gather(*(_collect(provider, p) for p in "abcd")), TIMEOUT
        )

    assert asyncio.run(main()) == [["t0 ", "t1 ", "t2 "]] * 4


def test_generate_is_not_passed_over_by_queued_streams(provider):
    """A waiting generate() call gets the model before streams queued after it."""
    pause = Pause()
    provider.llm = FakeLlama(provider.lock, pause=pause)

    async def main():
        first = asyncio.create_task(_collect(provider, "a"))
        await _wait_for(pause.entered.is_set)
        queued = [asyncio.create_task(_collect(provider, p)) for p in "bc"]
        provider.lock.acquire_called.clear()
        sync = asyncio.ensure_future(asyncio.to_thread(provider.generate, "q", 5))
        await _wait_for(provider.lock.acquire_called.is_set)
        pause.go.set()
        await asyncio.wait_for(asyncio.gather(first, *queued, sync), TIMEOUT)

    asyncio.run(main())

    assert provider.llm.calls == ["a", "q", "b", "c"]


def test_fair_lock_hands_over_in_arrival_order():
    """Each release goes to the longest waiter."""
    lock = lcp._FairLock()
    lock.acquire()
    order = []

    def waiter(name):
        lock.acquire()
        order.append(name)
        lock.release()

    threads = []
    for name in "xyz":
        before = len(lock._waiters)
        thread = threading.Thread(target=waiter, args=(name,))
        thread.start()
        threads.append(thread)
        while len(lock._waiters) == before:
            time.sleep(0.001)
    lock.release()
    for thread in threads:
        thread.join(TIMEOUT)

    assert order == ["x", "y", "z"]
    assert not lock.locked()


def test_fair_lock_waiter_gives_up_on_a_stuck_holder_and_leaves_the_queue():
    """A waiter that gives up is not handed the lock later."""
    lock = lcp._FairLock()
    lock.acquire()

    assert lock.acquire(stuck_after=0.1) is False
    assert not lock._waiters
    lock.release()
    assert not lock.locked()


def test_long_stream_that_keeps_producing_is_not_treated_as_stuck(provider):
    """Waiters only give up on a holder that stops making progress."""
    provider.llm = FakeLlama(provider.lock, tokens=6, step_delay=0.1)
    provider.lock_timeout = 0.3

    async def main():
        long = asyncio.create_task(_collect(provider, "a"))
        await _wait_for(lambda: provider.llm.produced > 0)
        queued = asyncio.create_task(_collect(provider, "b"))
        sync = asyncio.ensure_future(asyncio.to_thread(provider.generate, "q", 5))
        return await asyncio.wait_for(asyncio.gather(long, queued, sync), TIMEOUT)

    tokens = [f"t{i} " for i in range(6)]
    assert asyncio.run(main()) == [tokens, tokens, "".join(tokens).strip()]


def test_stream_ends_when_closing_it_fails(provider):
    """A failing close() is logged, and the stream and lock still finish."""
    provider.llm = FakeLlama(provider.lock, close_fails=True)

    tokens = asyncio.run(asyncio.wait_for(_collect(provider), TIMEOUT))

    assert tokens == ["t0 ", "t1 ", "t2 "]
    assert _is_idle(provider)


def test_stream_ends_when_the_worker_job_exits_without_a_result(provider):
    """The stream does not wait forever on a job that never reports back."""
    provider.llm = FakeLlama(provider.lock)
    provider._produce = lambda _job: None

    items = asyncio.run(asyncio.wait_for(_collect_with_status(provider), TIMEOUT))

    assert items == [("Sorry, an unexpected error occurred.", False)]
    assert _is_idle(provider)


def test_long_generate_call_that_keeps_producing_is_not_treated_as_stuck(provider):
    """generate() reports progress per token, so streams waiting on it wait."""
    provider.llm = FakeLlama(provider.lock, tokens=6, step_delay=0.1)
    provider.lock_timeout = 0.3

    async def main():
        sync = asyncio.ensure_future(asyncio.to_thread(provider.generate, "q", 5))
        await _wait_for(lambda: provider.llm.produced > 0)
        stream = asyncio.create_task(_collect(provider, "a"))
        return await asyncio.wait_for(asyncio.gather(sync, stream), TIMEOUT)

    tokens = [f"t{i} " for i in range(6)]
    assert asyncio.run(main()) == ["".join(tokens).strip(), tokens]


def test_slow_prompt_evaluation_is_not_treated_as_stuck(provider):
    """Before its first token the holder gets the longer first-token window."""
    pause = Pause()
    provider.llm = FakeLlama(provider.lock, pause=pause)
    provider.lock_timeout = 0.2

    async def main():
        first = asyncio.create_task(_collect(provider, "a"))
        await _wait_for(pause.entered.is_set)
        queued = asyncio.create_task(_collect(provider, "b"))
        provider.lock.acquire_called.clear()
        sync = asyncio.ensure_future(asyncio.to_thread(provider.generate, "q", 5))
        await _wait_for(provider.lock.acquire_called.is_set)
        await asyncio.sleep(0.6)
        pause.go.set()
        return await asyncio.wait_for(asyncio.gather(first, queued, sync), TIMEOUT)

    tokens = ["t0 ", "t1 ", "t2 "]
    assert asyncio.run(main()) == [tokens, tokens, "t0 t1 t2"]


def test_fair_lock_uses_the_first_token_window_until_the_first_touch():
    """The short limit only applies once the holder has produced a token."""
    lock = lcp._FairLock()
    lock.acquire()
    time.sleep(0.15)

    assert not lock.is_stuck(0.1, first_token_after=1.0)
    lock.touch()
    assert not lock.is_stuck(0.1, first_token_after=1.0)
    time.sleep(0.15)
    assert lock.is_stuck(0.1, first_token_after=1.0)
    lock.release()
    assert not lock.is_stuck(0.1, first_token_after=1.0)


@pytest.mark.parametrize("value", [30, 2.5])
def test_timeout_setting_keeps_valid_values(monkeypatch, value):
    """Positive numbers from config are used as is."""
    monkeypatch.setattr(lcp, "llm_config", {"lock_timeout_seconds": value})
    assert lcp._timeout_setting("lock_timeout_seconds", 300) == value


def test_timeout_setting_uses_default_when_missing(monkeypatch):
    """A missing key gives the default."""
    monkeypatch.setattr(lcp, "llm_config", {})
    assert lcp._timeout_setting("lock_timeout_seconds", 300) == 300


@pytest.mark.parametrize(
    "value", [0, -5, "300", None, True, float("nan"), float("inf")]
)
def test_timeout_setting_falls_back_on_invalid_values(monkeypatch, value):
    """Zero, negative, non-numeric and non-finite values give the default."""
    monkeypatch.setattr(lcp, "llm_config", {"first_token_timeout_seconds": value})
    assert lcp._timeout_setting("first_token_timeout_seconds", 900) == 900


def test_close_cancels_queued_streams_and_ends_the_worker(provider):
    """The running stream finishes, the queued one never starts, the thread exits."""
    pause = Pause()
    provider.llm = FakeLlama(provider.lock, tokens=2, pause=pause)

    async def main():
        running = asyncio.create_task(_collect(provider, "a"))
        await _wait_for(pause.entered.is_set)
        queued = asyncio.create_task(_collect_with_status(provider, "b"))
        await _wait_for(lambda: provider._stream_executor._work_queue.qsize() == 1)
        workers = list(provider._stream_executor._threads)
        provider.close()
        pause.go.set()
        replies = await asyncio.wait_for(asyncio.gather(running, queued), TIMEOUT)
        await _wait_for(lambda: not any(worker.is_alive() for worker in workers))
        return replies

    assert asyncio.run(main()) == [
        ["t0 ", "t1 "], [("Sorry, an unexpected error occurred.", False)]
    ]
    assert provider.llm.calls == ["a"]
    assert _is_idle(provider)


def test_streams_after_close_fail_without_starting_a_new_worker(provider):
    """A closed provider refuses streams instead of building a new executor."""
    provider.llm = FakeLlama(provider.lock)
    provider.close()
    executor = provider._stream_executor

    assert asyncio.run(_collect_with_status(provider)) == [
        ("Sorry, an unexpected error occurred.", False)
    ]
    assert provider._stream_executor is executor
    assert not provider.llm.calls


def test_close_twice_does_not_raise(provider):
    """A second close() is a no-op."""
    provider.close()
    provider.close()


def test_open_keeps_the_worker_of_a_provider_that_is_not_closed(provider):
    """The first app start must not replace the executor."""
    executor = provider._stream_executor
    provider.open()

    assert provider._stream_executor is executor


def test_open_and_close_without_llama_cpp_do_not_raise(monkeypatch):
    """The disabled provider has no worker, so there is nothing to do."""
    monkeypatch.setattr(lcp, "LLAMA_CPP_AVAILABLE", False)

    provider = lcp.LlamaCppProvider()
    provider.close()
    provider.open()
    assert provider._stream_executor is None


def test_generate_and_stream_with_status_handle_unavailable_gracefully(monkeypatch):
    """Missing llama-cpp-python returns (fallback, False) in both status paths."""
    monkeypatch.setattr(lcp, "LLAMA_CPP_AVAILABLE", False)

    provider = lcp.LlamaCppProvider()
    reply, ok = provider.generate_with_status("Prompt", max_tokens=10)
    assert not ok
    assert "LLM is not available" in reply

    items = asyncio.run(_collect_with_status(provider))
    assert len(items) == 1
    assert items[0][1] is False
    assert "LLM is not available" in items[0][0]


def test_generate_and_stream_with_status_handle_value_error_gracefully(provider):
    """ValueError from the model returns (fallback, False) in both status paths."""
    def fail_value_error(**_kwargs):
        raise ValueError("Invalid path")

    provider.llm = fail_value_error

    reply, ok = provider.generate_with_status("Prompt", max_tokens=10)
    assert not ok
    assert "LLM model could not be initialized" in reply
    assert _is_idle(provider)

    items = asyncio.run(_collect_with_status(provider))
    assert len(items) == 1
    assert items[0][1] is False
    assert "LLM model could not be initialized" in items[0][0]
    assert _is_idle(provider)


def test_generate_with_status_handles_runtime_error_gracefully(provider):
    """Runtime errors during normal generation return (fallback, False)."""
    provider.llm = FakeLlama(provider.lock, fail_at=1)

    reply, ok = provider.generate_with_status("Prompt", max_tokens=10)
    assert not ok
    assert "Sorry, something went wrong during generation." in reply
    assert _is_idle(provider)


def test_unexpected_programming_error_is_not_swallowed(provider):
    """Unexpected defects are not turned into ok=True responses."""
    def broken_llm(**_kwargs):
        raise TypeError("unexpected bug")

    provider.llm = broken_llm

    with pytest.raises(TypeError, match="unexpected bug"):
        provider.generate_with_status("Prompt", max_tokens=10)
    assert _is_idle(provider)

    items = asyncio.run(_collect_with_status(provider))
    assert items == [("Sorry, an unexpected error occurred.", False)]
    assert _is_idle(provider)
