"""Shared rate limiter (ratelimit.py). The Redis tests run when CARGOCLAIM_TEST_REDIS_URL points at a Redis server
(CI starts one; locally: docker run -p 6379:6379 redis:7-alpine)."""
import os, sys, uuid
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ratelimit  # noqa: E402
from observability import METRICS  # noqa: E402

REDIS = os.environ.get("CARGOCLAIM_TEST_REDIS_URL", "")
needs_redis = pytest.mark.skipif(not REDIS, reason="set CARGOCLAIM_TEST_REDIS_URL to run against a real Redis")


def test_in_process_window_limits_each_caller():
    rl = ratelimit.RateLimiter("api", per_min=2, redis_url="")
    assert [rl.check("a"), rl.check("a")] == [0, 0]
    assert 1 <= rl.check("a") <= 60 and rl.check("b") == 0
    assert rl.backend() == "memory"

def test_unreachable_redis_degrades_to_the_in_process_limit_not_to_no_limit():
    before = METRICS.counter_total("cargoclaim_ratelimit_fallback_total", limiter="mcp")
    rl = ratelimit.RateLimiter("mcp", per_min=2, redis_url="redis://127.0.0.1:1/0")      # nothing listens there
    assert [rl.check("a"), rl.check("a")] == [0, 0]
    assert rl.check("a") > 0                                                             # still limited
    assert rl.backend() == "memory"                                                      # cooling down, not retrying per call
    assert METRICS.counter_total("cargoclaim_ratelimit_fallback_total", limiter="mcp") == before + 1

@needs_redis
def test_two_processes_share_one_limit_through_redis():
    name = "test-" + uuid.uuid4().hex[:8]
    worker_a = ratelimit.RateLimiter(name, per_min=3, redis_url=REDIS)
    worker_b = ratelimit.RateLimiter(name, per_min=3, redis_url=REDIS)                  # a second worker process
    assert worker_a.backend() == "redis"
    assert [worker_a.check("tms"), worker_b.check("tms"), worker_a.check("tms")] == [0, 0, 0]
    assert worker_b.check("tms") > 0 and worker_a.check("tms") > 0                      # the 4th call is refused everywhere
    assert worker_b.check("other-caller") == 0
    assert ratelimit.RateLimiter("other-" + name, per_min=3, redis_url=REDIS).check("tms") == 0   # separate limits per name

@needs_redis
def test_redis_keys_hold_no_raw_caller_identity():
    import redis
    name = "test-" + uuid.uuid4().hex[:8]
    ratelimit.RateLimiter(name, per_min=5, redis_url=REDIS).check("ip:203.0.113.7")
    keys = [k.decode() for k in redis.Redis.from_url(REDIS).keys(f"cargoclaim:rl:{name}:*")]
    assert len(keys) == 1 and "203.0.113.7" not in keys[0]
    assert 0 < redis.Redis.from_url(REDIS).pttl(keys[0]) <= 60_000                       # expires with the window
