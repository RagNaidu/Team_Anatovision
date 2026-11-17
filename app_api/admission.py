"""The async admission gate for POST /api/ask, and the thread budget.

Why a gate in front of the worker threads (and not a semaphore inside the endpoint, as before):
  A synchronous endpoint holds one of the ~40 worker threads while it WAITS for a semaphore, so the 5th to 40th asker each parked a thread doing nothing.
  Those threads are the same ones /api/auth/me, /api/ask/status, chats and health need, so a burst of questions made every page of the site stall.
  Here the request waits on the event loop (an asyncio semaphore costs no thread) and takes a worker thread only after it has been admitted, so at most
  ASK_MAX_CONCURRENT threads are ever busy with questions. The thread pool is sized ASK_MAX_CONCURRENT + 32, so 32 threads are always left for the
  light endpoints, however many questions are waiting. Waiting is bounded: after GATEWAY_QUEUE_TIMEOUT_S the request gets 503 busy (it never hangs).

Env: ASK_MAX_CONCURRENT (default 8). The gateway limiter (src/gateway.py) is a second, separate limit on model requests in flight.
"""
import asyncio
import os
from contextlib import asynccontextmanager

import anyio

from src import gateway

EXTRA_THREADS = 32           # worker threads that are never used by questions: auth, status polls, chats, health, the rest of the API


def ask_max_concurrent():
    try:
        v = int(os.environ.get("ASK_MAX_CONCURRENT") or 8)
        return v if v > 0 else 8
    except ValueError:
        return 8


def thread_budget():
    return ask_max_concurrent() + EXTRA_THREADS


def configure_threads():
    """Set the size of the pool that every sync endpoint and dependency runs in. Call it from the running event loop (the lifespan)."""
    limiter = anyio.to_thread.current_default_thread_limiter()
    limiter.total_tokens = thread_budget()
    return limiter.total_tokens


class AskGate:
    """An asyncio semaphore of ASK_MAX_CONCURRENT places. Created for the event loop that uses it (tests run each request in a fresh loop)."""

    def __init__(self, places=None):
        self.places = places or ask_max_concurrent()
        self._loop = None
        self._sem = None
        self.waiting = 0

    def _semaphore(self):
        loop = asyncio.get_running_loop()
        if self._sem is None or loop is not self._loop:
            self._loop, self._sem = loop, asyncio.Semaphore(self.places)
        return self._sem

    async def acquire(self, timeout=None):
        """Take a place (see admit). The caller MUST call release() exactly once, when the work that the place pays for has really ended."""
        sem = self._semaphore()
        self.waiting += 1
        try:
            await asyncio.wait_for(sem.acquire(), gateway.queue_timeout() if timeout is None else timeout)
        except asyncio.TimeoutError:
            raise gateway.GatewayBusy() from None
        finally:
            self.waiting -= 1
        return sem

    @asynccontextmanager
    async def admit(self, timeout=None):
        """Wait for a place without holding a thread. GatewayBusy (-> 503 busy) after `timeout` (default GATEWAY_QUEUE_TIMEOUT_S)."""
        sem = self._semaphore()
        self.waiting += 1
        try:
            await asyncio.wait_for(sem.acquire(), gateway.queue_timeout() if timeout is None else timeout)
        except asyncio.TimeoutError:
            raise gateway.GatewayBusy() from None
        finally:
            self.waiting -= 1
        try:
            yield
        finally:
            sem.release()


def release(sem):
    sem.release()


def gate(app):
    g = getattr(app.state, "ask_gate", None)
    if g is None:
        g = app.state.ask_gate = AskGate()
    return g
