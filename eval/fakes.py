"""Test doubles shared by the eval scripts. No network: Gemini's HTTP call is replaced in-process."""
import os
from contextlib import contextmanager


@contextmanager
def fake_gemini(reply, captured=None):
    """Make llm.narrative_summary() receive `reply` instead of calling Gemini.
    If `captured` is a dict, the request body is stored in captured["body"] so tests can inspect what would be sent."""
    import requests

    class Response:
        def raise_for_status(self): pass
        def json(self): return {"candidates": [{"content": {"parts": [{"text": reply}]}}]}

    def post(url, json=None, **kwargs):
        if captured is not None: captured["body"] = json
        return Response()

    real_post, old_key = requests.post, os.environ.get("GOOGLE_API_KEY")
    requests.post = post
    if not old_key: os.environ["GOOGLE_API_KEY"] = "fake-key-for-test"   # also when the variable exists but is empty
    try:
        yield
    finally:
        requests.post = real_post
        if old_key is None: os.environ.pop("GOOGLE_API_KEY", None)
        else: os.environ["GOOGLE_API_KEY"] = old_key
