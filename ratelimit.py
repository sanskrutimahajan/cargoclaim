"""Per-caller rate limits shared by the REST API and the MCP server: a sliding one-minute window.

With CARGOCLAIM_REDIS_URL set, every worker process and container counts in the same Redis sorted set, so the limit
holds across processes. The window is updated by one Lua script (atomic) using Redis's own clock, so workers with
skewed clocks agree. Callers are stored as a hash, never as a raw IP address or user id.

If Redis is unreachable the limiter falls back to the in-process window (each process then allows the full limit)
and retries Redis after a short cooldown. It degrades to a weaker limit rather than to no limit, and the fallback is
counted in the cargoclaim_ratelimit_fallback_total metric.
"""
import hashlib, logging, threading, time, uuid
from collections import deque

import config
from observability import METRICS, log_event

WINDOW_S = 60
RETRY_REDIS_AFTER_S = 30

_LUA = """
local t = redis.call('TIME')
local now = tonumber(t[1]) * 1000 + math.floor(tonumber(t[2]) / 1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], 0, now - 60000)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[1]) then
  local oldest = redis.call('ZRANGE', KEYS[1], 0, 0, 'WITHSCORES')
  return math.max(1, math.ceil((tonumber(oldest[2]) + 60000 - now) / 1000))
end
redis.call('ZADD', KEYS[1], now, ARGV[2])
redis.call('PEXPIRE', KEYS[1], 60000)
return 0
"""


class RateLimiter:
    def __init__(self, name, per_min=None, redis_url=None):
        """name: 'api' or 'mcp' (separate limits). per_min: fixed limit, or None to read the config on every call.
        redis_url: None reads CARGOCLAIM_REDIS_URL; '' forces the in-process window."""
        self.name, self.per_min, self._url = name, per_min, redis_url
        self._hits, self._lock = {}, threading.Lock()
        self._redis, self._script, self._down_until = None, None, 0.0

    def limit(self):
        if self.per_min is not None: return self.per_min
        return config.MCP_RATE_LIMIT_PER_MIN if self.name == "mcp" else config.RATE_LIMIT_PER_MIN

    def backend(self):
        return "redis" if self._client() is not None else "memory"

    def check(self, caller):
        """0 if the call is allowed (and counted), else the seconds to wait."""
        r = self._client()
        if r is not None:
            key = f"cargoclaim:rl:{self.name}:{hashlib.sha256(str(caller).encode()).hexdigest()[:24]}"
            try:
                return int(self._script(keys=[key], args=[self.limit(), uuid.uuid4().hex]))
            except Exception as e:                       # Redis down or slow: degrade, never fail open
                self._down(e)
        return self._local(caller)

    def reset(self):
        with self._lock: self._hits.clear()

    # ------------------------------------------------------------ internals
    def _client(self):
        url = config.REDIS_URL if self._url is None else self._url
        if not url or time.monotonic() < self._down_until: return None
        if self._redis is None:
            try:
                import redis
                self._redis = redis.Redis.from_url(url, socket_connect_timeout=0.3, socket_timeout=0.3)
                self._script = self._redis.register_script(_LUA)
            except Exception as e:
                self._down(e); return None
        return self._redis

    def _down(self, e):
        self._down_until = time.monotonic() + RETRY_REDIS_AFTER_S
        self._redis = None
        METRICS.inc("cargoclaim_ratelimit_fallback_total", limiter=self.name)
        log_event("ratelimit_redis_unavailable", level=logging.WARNING, limiter=self.name, error=type(e).__name__)

    def _local(self, caller):
        now = time.monotonic()
        with self._lock:
            q = self._hits.setdefault(caller, deque())
            while q and now - q[0] > WINDOW_S: q.popleft()
            if len(q) >= self.limit(): return max(1, int(WINDOW_S - (now - q[0])))
            q.append(now)
        return 0
