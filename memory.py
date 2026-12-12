"""Long-term (user-level) memory: small JSON profile. Short-term memory = the graph state / Streamlit session."""
import json, os, tempfile, threading
import config, tools
P = config.DATA_DIR / "memory" / "profile.json"
_LOCK = threading.RLock()

def load_profile():
    try: return json.loads(P.read_text())
    except Exception: return {}

def save_profile(profile):
    """Atomic write (temp file + rename) under a lock, so concurrent requests can never leave a half-written profile."""
    with _LOCK:
        P.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=P.parent, suffix=".tmp")
        with os.fdopen(fd, "w") as f: json.dump(profile, f, indent=2)
        os.replace(tmp, P)

SEED = config.ROOT / "memory" / "profile.json"


def seed_profile():
    """First start on an empty data volume (e.g. a fresh container): copy the shipped demo profile so shipper history is not blank.
    Never overwrites an existing profile. Called by the UI at start-up, not by the pipeline."""
    try:
        if not P.exists() and SEED.exists() and SEED.resolve() != P.resolve():
            P.parent.mkdir(parents=True, exist_ok=True); P.write_text(SEED.read_text())
    except OSError:
        pass


MAX_SHIPPER = 120

def remember_gap(shipper, item):
    """Called only after the coordinator confirms a recurring issue. Validated so memory cannot be poisoned with junk."""
    if item not in tools.FORMAL:
        raise ValueError(f"'{item}' is not a known document type")
    if not shipper or len(shipper) > MAX_SHIPPER or not shipper.isprintable():
        raise ValueError("Shipper name is missing, too long or contains unprintable characters")
    with _LOCK:                                  # read-modify-write must not interleave
        p = load_profile(); gaps = p.setdefault("recurring_gaps", {}).setdefault(shipper, [])
        if item not in gaps: gaps.append(item)
        save_profile(p)
