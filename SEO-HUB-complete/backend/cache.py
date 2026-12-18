"""
backend/cache.py

Disk cache for API responses, keyed on every parameter that affects the result.

Why on disk and not st.cache_data: Streamlit's cache dies with the process, and
the expensive calls here are the ones you repeat across app restarts while
iterating on a report. A cached PageSpeed run also saves real quota.

DataFrames are stored as split-orientation JSON so a round trip returns a
DataFrame, not a dict that silently breaks every caller downstream.
"""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any, Callable

import pandas as pd

CACHE_DIR = Path(os.environ.get("SEO_HUB_CACHE_DIR",
                                Path.home() / ".cache" / "rankuno-seo-hub"))
DEFAULT_TTL_SECONDS = int(os.environ.get("SEO_HUB_CACHE_TTL", 6 * 3600))

_DF_MARKER = "__dataframe__"


def _encode(obj: Any) -> Any:
    if isinstance(obj, pd.DataFrame):
        return {_DF_MARKER: obj.to_json(orient="split", date_format="iso")}
    if isinstance(obj, dict):
        return {k: _encode(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_encode(v) for v in obj]
    return obj


def _decode(obj: Any) -> Any:
    if isinstance(obj, dict):
        if _DF_MARKER in obj and len(obj) == 1:
            from io import StringIO
            return pd.read_json(StringIO(obj[_DF_MARKER]), orient="split")
        return {k: _decode(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_decode(v) for v in obj]
    return obj


def make_key(*parts: Any) -> str:
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def get(key: str, ttl: int | None = None) -> Any | None:
    ttl = DEFAULT_TTL_SECONDS if ttl is None else ttl
    if ttl <= 0:
        return None
    path = CACHE_DIR / f"{key}.json"
    if not path.exists():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    if time.time() - payload.get("stored_at", 0) > ttl:
        return None
    return _decode(payload.get("value"))


def put(key: str, value: Any) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        (CACHE_DIR / f"{key}.json").write_text(
            json.dumps({"stored_at": time.time(), "value": _encode(value)}),
            encoding="utf-8")
    except (OSError, TypeError):
        pass  # caching is best effort, never fatal


def cached(key: str, producer: Callable[[], Any], ttl: int | None = None) -> tuple[Any, bool]:
    """Returns (value, was_cached)."""
    hit = get(key, ttl)
    if hit is not None:
        return hit, True
    value = producer()
    put(key, value)
    return value, False


def clear() -> int:
    if not CACHE_DIR.exists():
        return 0
    n = 0
    for f in CACHE_DIR.glob("*.json"):
        try:
            f.unlink()
            n += 1
        except OSError:
            pass
    return n


def stats() -> dict[str, Any]:
    if not CACHE_DIR.exists():
        return {"files": 0, "size_mb": 0.0, "dir": str(CACHE_DIR)}
    files = list(CACHE_DIR.glob("*.json"))
    return {
        "files": len(files),
        "size_mb": round(sum(f.stat().st_size for f in files) / 1_048_576, 2),
        "dir": str(CACHE_DIR),
    }
