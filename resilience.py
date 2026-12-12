"""Failure handling for the one external dependency (the optional LLM): retries with backoff, a total deadline, and a circuit breaker."""
import random, threading, time
import config
from observability import METRICS


class NonRetryable(Exception):
    """Client errors (bad key, bad request) will not succeed on retry, so fail fast."""


class CircuitBreaker:
    """closed -> (N consecutive failures) -> open for a cooldown -> half-open (one trial call) -> closed on success."""
    def __init__(self, threshold=None, cooldown=None, clock=time.monotonic):
        self.threshold = threshold or config.BREAKER_THRESHOLD; self.cooldown = cooldown or config.BREAKER_COOLDOWN_S
        self.clock, self.fails, self.opened_at, self._lock = clock, 0, None, threading.Lock()

    @property
    def state(self):
        with self._lock:
            if self.opened_at is None: return "closed"
            return "half-open" if self.clock() - self.opened_at >= self.cooldown else "open"

    def allow(self): return self.state != "open"

    def success(self):
        with self._lock: self.fails, self.opened_at = 0, None
        METRICS.set("cargoclaim_llm_breaker_open", 0)

    def failure(self):
        with self._lock:
            self.fails += 1
            if self.fails >= self.threshold or self.opened_at is not None: self.opened_at = self.clock()
        if self.opened_at is not None: METRICS.set("cargoclaim_llm_breaker_open", 1)


def call_with_retries(fn, retries=None, deadline_s=None, base_delay=0.5, sleep=time.sleep, clock=time.monotonic):
    """Run fn(); on an exception retry with exponential backoff and jitter until the retries or the total deadline run out."""
    retries = config.LLM_MAX_RETRIES if retries is None else retries
    deadline = clock() + (config.LLM_DEADLINE_S if deadline_s is None else deadline_s)
    attempt = 0
    while True:
        try:
            return fn()
        except NonRetryable:
            raise
        except Exception:
            attempt += 1
            delay = base_delay * (2 ** (attempt - 1)) * (0.5 + random.random())
            if attempt > retries or clock() + delay >= deadline: raise
            METRICS.inc("cargoclaim_llm_retries_total"); sleep(delay)
