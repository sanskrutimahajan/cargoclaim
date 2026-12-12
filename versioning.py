"""What exactly produced a result? App version, prompt hash, knowledge-base hash, model and build. Stamped on logs and /version
so any answer (or regression) can be traced to a specific prompt, rules and data version."""
import hashlib, os
from functools import lru_cache
from pathlib import Path
import config

ROOT = Path(__file__).parent
APP_VERSION = (ROOT / "VERSION").read_text().strip() if (ROOT / "VERSION").exists() else "0.0.0"


def _hash(parts): return hashlib.sha256(b"".join(parts)).hexdigest()[:12]


@lru_cache(maxsize=1)
def kb_hash():
    """Hash of every checklist, the standards and the guidance KB: change an insurer rule and this changes."""
    files = sorted((ROOT / "data").glob("*.json"))
    return _hash([p.name.encode() + p.read_bytes() for p in files])


@lru_cache(maxsize=1)
def prompt_hash():
    import ai_reader, json, llm
    return _hash([llm.SYSTEM.encode(), ai_reader.SYSTEM.encode(), json.dumps(ai_reader.SCHEMA, sort_keys=True).encode()])


def provenance():
    return {"app_version": APP_VERSION, "build": config.BUILD_SHA, "env": config.ENV, "prompt_hash": prompt_hash(), "kb_hash": kb_hash(),
            "model": config.GEMINI_MODEL, "llm_enabled": bool(os.environ.get("GOOGLE_API_KEY")),
            "reader_mode": config.READER_MODE}
