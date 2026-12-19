"""Unit tests for LlamaCppProvider.generate_stream with a fake llama model."""

import asyncio
import gc
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from itertools import groupby
from typing import Optional

import pytest

from api.models import llama_cpp_provider as lcp

TIMEOUT = 5


class TrackedLock:
    """threading.Lock that signals when someone starts waiting for it."""

    def __init__(self):
        self._lock = threading.Lock()
        self.acquire_called = threading.Event()

    def acquire(self):
        """Wait for the lock, flagging that a waiter showed up."""
        self.acquire_called.set()
        if not self._lock.acquire(timeout=TIMEOUT):  # pylint: disable=consider-using-with
            raise TimeoutError("lock was never released")
        return True

    def release(self):
        """Release the lock."""
        self._lock.release()

    def locked(self):
        """Whether the lock is held."""
        return self._lock.locked()

    def __enter__(self):
        return self.acquire()

    def __exit__(self, *_exc):
        self.release()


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
    created_on: Optional[int] = None
    steps: list = field(default_factory=list)
    produced: int = 0
    closed: bool = False

    def __call__(self, prompt, stream=False, **_kwargs):
        if not stream:
            return {"choices": [{"text": f" {prompt} "}]}

        self.created_on = threading.get_ident()
        if self.create_pause:
            self.create_pause.entered.set()
            if not self.create_pause.go.wait(TIMEOUT):
                raise TimeoutError("create was never released")

        def gen():
            try:
                for i in range(self.tokens):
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

        return gen()


@pytest.fixture(name="provider")
def provider_fixture(monkeypatch):
    """Provider with real locks and the llama import check bypassed."""
    monkeypatch.setattr(lcp, "LLAMA_CPP_AVAILABLE", True)
    instance = object.__new__(lcp.LlamaCppProvider)
    instance.lock = TrackedLock()
    # pylint: disable=protected-access
    instance._stream_gate = asyncio.Lock()
    instance._stream_executor = ThreadPoolExecutor(max_workers=1)
    yield instance
    instance._stream_executor.shutdown(wait=True)


async def _collect(provider, prompt="p"):
    """Drain generate_stream into a list."""
    return [token async for token in provider.generate_stream(prompt, 10)]


async def _wait_for(condition):
    """Poll until condition() is true, failing after TIMEOUT seconds."""
    for _ in range(TIMEOUT * 200):
        if condition():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("condition was never met")


def _is_idle(provider):
    # pylint: disable=protected-access
    return not provider.lock.locked() and not provider._stream_gate.locked()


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

    assert asyncio.run(main()) == (["t0 ", "t1 ", "t2 "], "q")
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
    """A failure mid-stream yields the fallback text and frees the lock."""
    provider.llm = FakeLlama(provider.lock, fail_at=1)

    tokens = asyncio.run(_collect(provider))

    assert tokens == ["t0 ", "Sorry, an unexpected error occurred."]
    assert _is_idle(provider)


def test_client_leaving_early_stops_generation_and_frees_lock(provider):
    """Closing the stream stops generation and frees the lock."""
    provider.llm = FakeLlama(provider.lock, tokens=5)

    async def main():
        stream = provider.generate_stream("p", 10)
        first = await anext(stream)
        await stream.aclose()
        return first

    assert asyncio.run(main()) == "t0 "
    assert provider.llm.produced == 1
    assert provider.llm.closed
    assert _is_idle(provider)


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
    # pylint: disable=protected-access
    provider._stream_executor = _NoThreadExecutor(max_workers=1)

    async def main():
        first = await _collect(provider)
        second = await asyncio.wait_for(_collect(provider), TIMEOUT)
        return first, second

    first, second = asyncio.run(main())

    assert first == ["Sorry, an unexpected error occurred."]
    assert second == ["t0 ", "t1 ", "t2 "]
    assert _is_idle(provider)


@pytest.mark.parametrize("fail_at", [None, 0])
def test_cancel_right_after_a_step_finishes_still_cleans_up(provider, fail_at):
    """Cancelling between a finished step and the stream resuming frees both locks."""
    provider.llm = FakeLlama(provider.lock, fail_at=fail_at)
    unhandled = []

    async def main():
        loop = asyncio.get_running_loop()
        loop.set_exception_handler(lambda _loop, context: unhandled.append(context))
        # pylint: disable=protected-access
        submit = provider._submit
        task = None

        def submit_then_cancel(loop, func, *args):
            future = submit(loop, func, *args)
            if func is next:
                future.add_done_callback(lambda _: task.cancel())
            return future

        provider._submit = submit_then_cancel
        task = asyncio.create_task(_collect(provider))
        with pytest.raises(asyncio.CancelledError):
            await task
        await _wait_for(lambda: _is_idle(provider))
        gc.collect()
        await asyncio.sleep(0)

    asyncio.run(main())

    assert not unhandled
    assert provider.llm.closed
