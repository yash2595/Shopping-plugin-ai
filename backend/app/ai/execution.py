"""Bounded, process-local provider admission shared by chat and review requests.

Brain admission: har model attempt (retry samet) yahan se guzarta hai, taaki
retry cost/rate cap ko chupke se bypass na kare. Per-user aur global DB
admission (usage counters, routers/services me) primary cap hai; ye
process-local cap uske upar ek aur seema hai. Cap hit hone par brain
flagged rules fallback par jata hai, jhootha model jawab nahi deta.
"""

import asyncio
import datetime
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from threading import BoundedSemaphore
from typing import Callable, TypeVar

from app.ai.contracts import AIProviderError
from app.config import get_settings

T = TypeVar("T")


class ProviderExecutor:
    def __init__(self, capacity: int):
        self._slots = BoundedSemaphore(capacity)
        self._pool = ThreadPoolExecutor(max_workers=capacity, thread_name_prefix="ai-provider")

    def call(self, operation: Callable[[], T], *, timeout: float) -> T:
        if not self._slots.acquire(blocking=False):
            raise AIProviderError("PROVIDER_BUSY")
        try:
            future = self._pool.submit(operation)
        except Exception:
            self._slots.release()
            raise
        # A running thread cannot be killed. Retain its slot until it really exits;
        # otherwise repeated timeouts could create unbounded provider concurrency.
        future.add_done_callback(lambda _: self._slots.release())
        try:
            return future.result(timeout=timeout)
        finally:
            future.cancel()

    def close(self):
        self._pool.shutdown(wait=False, cancel_futures=True)


@lru_cache
def get_provider_executor() -> ProviderExecutor:
    return ProviderExecutor(get_settings().AI_MAX_CONCURRENT_CALLS)


class BrainAdmission:
    """Async per-attempt admission for brain model calls.

    Daily cap wahi config value hai jo DB global admission use karta hai
    (GLOBAL_AI_REQUESTS_PER_DAY); counter process-local hai aur UTC din
    badalne par reset hota hai. Concurrency ChatProvider ke semaphore se
    pehle hi bounded hai; ye cap khaas taur par attempts ginata hai.
    """

    def __init__(self, daily_cap: int):
        if daily_cap < 1:
            raise ValueError("daily_cap must be positive")
        self.daily_cap = daily_cap
        self._day: datetime.date | None = None
        self._count = 0
        self._lock = asyncio.Lock()

    async def __call__(self) -> None:
        from shopping_ai.brain import AdmissionDenied

        async with self._lock:
            today = datetime.datetime.now(datetime.timezone.utc).date()
            if self._day != today:
                self._day, self._count = today, 0
            if self._count >= self.daily_cap:
                raise AdmissionDenied("BRAIN_DAILY_CAP_REACHED")
            self._count += 1

    @property
    def used_today(self) -> int:
        return self._count
