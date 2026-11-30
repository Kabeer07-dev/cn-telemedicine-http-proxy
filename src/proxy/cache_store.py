"""
src/proxy/cache_store.py - Thread-safe in-memory cache store with LRU eviction.
Standard library only: threading, time, typing.
"""

import threading
import time
from typing import Dict, Any, Optional, Tuple
from src.common.socket_utils import parse_http_date


def parse_cache_control(cc_str: Optional[str]) -> Dict[str, Any]:
    """Parses a Cache-Control header into directives."""
    directives: Dict[str, Any] = {
        "no_store": False,
        "private": False,
        "no_cache": False,
        "public": False,
        "must_revalidate": False,
        "max_age": None
    }
    if not cc_str:
        return directives

    parts = [p.strip() for p in cc_str.lower().split(",")]
    for part in parts:
        if part == "no-store":
            directives["no_store"] = True
        elif part == "private":
            directives["private"] = True
        elif part == "no-cache":
            directives["no_cache"] = True
        elif part == "public":
            directives["public"] = True
        elif part == "must-revalidate":
            directives["must_revalidate"] = True
        elif part.startswith("max-age="):
            try:
                directives["max_age"] = int(part.split("=")[1])
            except ValueError:
                pass
    return directives


class CacheEntry:
    """Represents a cached HTTP response object with freshness metadata."""

    def __init__(
        self,
        status_code: int,
        headers: Dict[str, str],
        body: bytes,
        etag: Optional[str],
        last_modified: Optional[str],
        stored_at: float,
        max_age: Optional[int],
        no_cache: bool
    ):
        self.status_code = status_code
        self.headers = headers
        self.body = body
        self.etag = etag
        self.last_modified = last_modified
        self.stored_at = stored_at
        self.max_age = max_age
        self.no_cache = no_cache
        self.size_bytes = len(body) + sum(len(k) + len(v) for k, v in headers.items())
        self.last_accessed = stored_at

    def is_fresh(self, current_time: Optional[float] = None) -> bool:
        """Determines if the entry is fresh. Entries with no-cache are never fresh without revalidation."""
        if self.no_cache:
            return False
        if self.max_age is None:
            return False
        now = current_time or time.time()
        return (now - self.stored_at) < self.max_age

    def age_seconds(self, current_time: Optional[float] = None) -> int:
        now = current_time or time.time()
        return max(0, int(now - self.stored_at))


class CacheStore:
    """Thread-safe LRU in-memory cache store with policy enforcement."""

    def __init__(self, max_cache_mb: float = 50.0, policy: str = "honor"):
        self.max_bytes = int(max_cache_mb * 1024 * 1024)
        self.policy = policy.lower()  # "honor", "revalidate-always", "no-cache"
        self._lock = threading.Lock()
        self._store: Dict[str, CacheEntry] = {}
        self.current_bytes = 0

    def get(self, path: str) -> Optional[CacheEntry]:
        """Retrieves an entry by path, updating its LRU access time."""
        if self.policy == "no-cache":
            return None

        with self._lock:
            entry = self._store.get(path)
            if entry:
                entry.last_accessed = time.time()
            return entry

    def put(
        self,
        path: str,
        status_code: int,
        headers: Dict[str, str],
        body: bytes
    ) -> Tuple[bool, str]:
        """
        Stores response in cache if cacheable.
        Returns: (stored_flag, reason_code)
        """
        if self.policy == "no-cache":
            return False, "policy_no_cache"

        # Only 200 OK responses can be cached
        if status_code != 200:
            return False, "status_not_cacheable"

        cc_header = ""
        for k, v in headers.items():
            if k.lower() == "cache-control":
                cc_header = v
                break

        cc = parse_cache_control(cc_header)

        # NEVER store no-store or private responses (e.g. /patient/report/*)
        if cc["no_store"] or cc["private"]:
            return False, "private_no_store"

        # Check Content-Length to avoid caching empty bodies for non-empty resources (e.g. from HEAD requests)
        cl = None
        for k, v in headers.items():
            if k.lower() == "content-length":
                try:
                    cl = int(v)
                except ValueError:
                    pass
                break
        if cl is not None and cl > 0 and len(body) == 0:
            return False, "empty_body_for_non_empty_content"

        # Extract etag and last-modified
        etag = None
        last_modified = None
        for k, v in headers.items():
            lk = k.lower()
            if lk == "etag":
                etag = v
            elif lk == "last-modified":
                last_modified = v

        entry = CacheEntry(
            status_code=status_code,
            headers=dict(headers),
            body=body,
            etag=etag,
            last_modified=last_modified,
            stored_at=time.time(),
            max_age=cc["max_age"],
            no_cache=cc["no_cache"]
        )

        with self._lock:
            # Check if updating an existing entry
            if path in self._store:
                self.current_bytes -= self._store[path].size_bytes
                del self._store[path]

            # Enforce LRU eviction if space is exceeded
            while (self.current_bytes + entry.size_bytes) > self.max_bytes and self._store:
                oldest_key = min(self._store.keys(), key=lambda k: self._store[k].last_accessed)
                evicted = self._store.pop(oldest_key)
                self.current_bytes -= evicted.size_bytes

            self._store[path] = entry
            self.current_bytes += entry.size_bytes

        return True, "stored_successfully"

    def update_revalidated(self, path: str, new_headers: Dict[str, str]) -> Optional[CacheEntry]:
        """Updates timestamp and headers of a 304-revalidated entry."""
        with self._lock:
            entry = self._store.get(path)
            if not entry:
                return None
            entry.stored_at = time.time()
            entry.last_accessed = time.time()
            for k, v in new_headers.items():
                entry.headers[k] = v
            return entry

    def clear(self):
        """Clears all cached entries and resets size."""
        with self._lock:
            self._store.clear()
            self.current_bytes = 0
