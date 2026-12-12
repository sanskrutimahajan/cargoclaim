"""Gunicorn settings for the REST API. Scale by adding workers (CPU) or container replicas (load balancer / autoscaler)."""
import os

bind = f"0.0.0.0:{os.environ.get('PORT', '8000')}"
# Default 2: inside a container cpu_count() reports the HOST's cores, which can start too many workers and run a small
# instance (e.g. a 512 MB free tier) out of memory. Raise WEB_CONCURRENCY to match the instance's real CPUs.
# Note: rate limiter, response cache and /metrics counters live in each worker's memory (shared state needs Redis).
workers = int(os.environ.get("WEB_CONCURRENCY", 2))
threads = int(os.environ.get("GUNICORN_THREADS", 4))            # LLM calls wait on the network, so threads overlap that wait
worker_class = "gthread"
timeout = 60                                                    # kill a stuck worker; LLM calls are capped at 10 s x retries well below this
graceful_timeout = 30                                           # finish in-flight requests on SIGTERM (rolling deploys)
keepalive = 5
max_requests = 2000                                             # recycle workers to bound memory growth
max_requests_jitter = 200
accesslog = None                                                # app writes structured JSON logs itself
errorlog = "-"
