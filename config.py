"""Runtime configuration, read from environment variables so the same image runs locally, in CI and in production.
Defaults reproduce the Assignment 5 behaviour exactly (files next to the code), so nothing changes unless a variable is set."""
import os
from pathlib import Path

ROOT = Path(__file__).parent


def _int(name, default):
    try: return int(os.environ.get(name, default))
    except ValueError: return default


def _float(name, default):
    try: return float(os.environ.get(name, default))
    except ValueError: return default


ENV = os.environ.get("CARGOCLAIM_ENV", "dev")                          # dev | staging | prod
DATA_DIR = Path(os.environ.get("CARGOCLAIM_DATA_DIR", ROOT))           # mount a volume here in production
LOG_LEVEL = os.environ.get("CARGOCLAIM_LOG_LEVEL", "INFO").upper()
BUILD_SHA = os.environ.get("BUILD_SHA", "dev")                         # set by CI at image build time
# "Today" for deadline countdowns in the UI. The synthetic claims are dated March to June 2026, so the demo pins a date
# inside that window; set CARGOCLAIM_AS_OF=today in real use.
AS_OF = os.environ.get("CARGOCLAIM_AS_OF", "2026-04-08")

# API
API_KEYS = {k.strip() for k in os.environ.get("CARGOCLAIM_API_KEYS", "").split(",") if k.strip()}
RATE_LIMIT_PER_MIN = _int("CARGOCLAIM_RATE_LIMIT_PER_MIN", 60)         # per API key (or per IP when keys are off)
MAX_BODY_BYTES = _int("CARGOCLAIM_MAX_BODY_BYTES", 400_000)            # above security.MAX_CHARS; rejected before parsing
CACHE_SIZE = _int("CARGOCLAIM_CACHE_SIZE", 256)                        # identical bundle + insurer + profile => cached result

# MCP server over HTTP (mcp_server.py --http). Tokens: mcp_auth.py. The JWT secret is only read from the environment.
MCP_HOST = os.environ.get("CARGOCLAIM_MCP_HOST", "127.0.0.1")
MCP_PORT = _int("CARGOCLAIM_MCP_PORT", 8100)
MCP_PUBLIC_URL = os.environ.get("CARGOCLAIM_MCP_PUBLIC_URL", f"http://127.0.0.1:{MCP_PORT}")   # token audience = this + /mcp
MCP_ALLOWED_HOSTS = [h.strip() for h in os.environ.get("CARGOCLAIM_MCP_ALLOWED_HOSTS", "").split(",") if h.strip()]
MCP_RATE_LIMIT_PER_MIN = _int("CARGOCLAIM_MCP_RATE_LIMIT_PER_MIN", 60)   # per caller (token subject)
# Shared rate-limit store for the API and MCP server (ratelimit.py). Unset: each process keeps its own window.
REDIS_URL = os.environ.get("CARGOCLAIM_REDIS_URL", "")
#   local : HS256 tokens from `python mcp_auth.py issue` (needs CARGOCLAIM_MCP_JWT_SECRET)
#   oidc  : RS256 access tokens from an OAuth 2.1 / OpenID Connect provider (Keycloak in docker-compose), keys from JWKS
MCP_AUTH = os.environ.get("CARGOCLAIM_MCP_AUTH", "local").lower()
MCP_OIDC_ISSUER = os.environ.get("CARGOCLAIM_MCP_OIDC_ISSUER", "http://localhost:8180/realms/cargoclaim")
MCP_OIDC_JWKS_URL = os.environ.get("CARGOCLAIM_MCP_OIDC_JWKS_URL", MCP_OIDC_ISSUER.rstrip("/") + "/protocol/openid-connect/certs")

# LLM (optional narrative summary). It is never on the critical path: failures degrade to the rule-based result.
LLM_TIMEOUT_S = _float("CARGOCLAIM_LLM_TIMEOUT_S", 10)
LLM_MAX_RETRIES = _int("CARGOCLAIM_LLM_MAX_RETRIES", 2)
LLM_DEADLINE_S = _float("CARGOCLAIM_LLM_DEADLINE_S", 20)               # total budget across retries
BREAKER_THRESHOLD = _int("CARGOCLAIM_BREAKER_THRESHOLD", 5)            # consecutive failures before the breaker opens
BREAKER_COOLDOWN_S = _float("CARGOCLAIM_BREAKER_COOLDOWN_S", 60)
PRICE_IN_PER_M = _float("CARGOCLAIM_PRICE_IN_PER_M", 0.0)              # USD per 1M input tokens (set from your provider's price list)
PRICE_OUT_PER_M = _float("CARGOCLAIM_PRICE_OUT_PER_M", 0.0)

# AI reader (Gemini reads fields the rules could not read; code verifies every value). See ai_reader.py.
#   rules  : rules only, no model call
#   hybrid : rules first; the model is asked only about fields the rules missed (default)
#   ai     : the model reads every formal document; rules are not used for those fields (for the comparison)
# Without GOOGLE_API_KEY every mode behaves as "rules", so the app and the tests run offline.
READER_MODE = os.environ.get("CARGOCLAIM_READER", "hybrid").lower()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
