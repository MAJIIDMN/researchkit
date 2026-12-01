"""A small JSON file cache under `.cache/` (git-ignored: search results may not be redistributed)."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any


class JsonCache:
    def __init__(self, root: str | Path | None, ttl_s: float = 7 * 24 * 3600) -> None:
        self.root = Path(root) if root else None
        self.ttl_s = ttl_s

    def _path(self, key: str) -> Path:
        assert self.root is not None
        return self.root / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"

    def get(self, key: str) -> Any | None:
        if self.root is None:
            return None
        path = self._path(key)
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        if time.time() - entry.get("ts", 0) > self.ttl_s:
            return None
        return entry.get("value")

    def set(self, key: str, value: Any) -> None:
        if self.root is None:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        self._path(key).write_text(
            json.dumps({"ts": time.time(), "key": key, "value": value}), encoding="utf-8"
        )
