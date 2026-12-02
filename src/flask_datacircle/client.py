"""The client of Datacircle's open API: find the best GTM APIs. The API needs no key: https://api.datacircle.dev/v1
(its spec: https://api.datacircle.dev/v1/openapi.json). More at https://datacircle.dev"""

import gzip
import hashlib
import http.client
import json
import logging
import socket
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict
from typing import Any, Dict, Optional, Tuple
from urllib.parse import quote, urlencode

BASE_URL = "https://api.datacircle.dev/v1"
VERSION = "0.1.0"
USER_AGENT = f"flask-datacircle/{VERSION} (+https://datacircle.dev)"

logger = logging.getLogger("flask_datacircle")


class DatacircleError(Exception):
    """A call that failed. status is what the blueprint of this package answers: the API's own 400, 404 or 429 when it
    refused the call, 502 when it failed or couldn't be reached, 504 when it didn't answer within the timeout."""

    def __init__(self, status: int, message: str, api_status: Optional[int] = None, body: Optional[Dict[str, Any]] = None,
                 retry_after: Optional[str] = None) -> None:
        super().__init__(message)
        self.status = status
        #: The API's own words, like "no API has the slug bright-data".
        self.message = message
        #: The API's status, None when it didn't answer.
        self.api_status = api_status
        #: The API's JSON answer, like {"error", "slugs"} for an unknown API.
        self.body = body
        #: The API's Retry-After on a 429.
        self.retry_after = retry_after


class MemoryCache:
    """The cache a client keeps answers in by default: in the process, up to max_bytes of answers, the oldest dropped
    first. Any object with get(key) and set(key, value, timeout) does instead, like Flask-Caching's Cache."""

    def __init__(self, max_bytes: int = 32 * 1024 * 1024) -> None:
        self.max_bytes = max_bytes
        self._kept: "OrderedDict[str, Tuple[float, bytes]]" = OrderedDict()
        self._bytes = 0
        self._lock = threading.Lock()

    def get(self, key: str) -> Optional[bytes]:
        with self._lock:
            kept = self._kept.get(key)
            if kept is None:
                return None
            if kept[0] <= time.monotonic():
                self._drop(key)
                return None
            return kept[1]

    def set(self, key: str, value: bytes, timeout: Optional[int] = None) -> None:
        if len(value) > self.max_bytes:
            return
        with self._lock:
            if key in self._kept:
                self._drop(key)
            self._kept[key] = (time.monotonic() + (timeout or 3600), value)
            self._bytes += len(value)
            while self._bytes > self.max_bytes:
                self._drop(next(iter(self._kept)))

    def clear(self) -> None:
        with self._lock:
            self._kept.clear()
            self._bytes = 0

    def _drop(self, key: str) -> None:
        self._bytes -= len(self._kept.pop(key)[1])


def _unpacked(raw: bytes, encoding: Optional[str]) -> bytes:
    # Some answers are over 10 MB whole: gzip is asked, and urllib leaves it to us to unpack.
    return gzip.decompress(raw) if (encoding or "").strip().lower() == "gzip" else raw


def _timed_out(error: BaseException) -> bool:
    reason = getattr(error, "reason", error)
    return isinstance(reason, (socket.timeout, TimeoutError))


class DatacircleClient:
    """The four calls of Datacircle's open API. No key. Each gives the API's JSON as it is; a call that fails raises a
    DatacircleError in the API's words.

    timeout: seconds to wait for the API, the wait on a 429 too. cache: where answers are kept, a MemoryCache when left
    out, None for no cache. cache_timeout: seconds an answer is kept."""

    def __init__(self, *, base_url: str = BASE_URL, timeout: float = 30, cache: Any = "memory",
                 cache_timeout: int = 3600) -> None:
        self.base_url = (base_url or BASE_URL).rstrip("/")
        self.timeout = float(timeout)
        self.cache = MemoryCache() if cache == "memory" else cache
        self.cache_timeout = cache_timeout

    def list_apis(self) -> list:
        """GET /apis: every API on the sheet, in its order, with its slug, its counts and its best plan."""
        return json.loads(self.raw("/apis"))

    def best_plans(self, slug: str, *, limit: Optional[int] = None) -> dict:
        """GET /apis/{slug}/best: the API's plans, best first by score, each with its rank. limit: 1 to 50, 10 when None."""
        return json.loads(self.raw(f"/apis/{quote(slug, safe='')}/best", {"limit": limit}))

    def search_plans(self, *, api: Optional[str] = None, query: Optional[str] = None, sort: Optional[str] = None,
                     limit: Optional[int] = None, offset: Optional[int] = None) -> dict:
        """GET /plans: every plan, or an API's, or those whose provider or plan name holds every word of query.
        sort: score (the default), provider or price. limit: 1 to 50, 10 when None."""
        return json.loads(self.raw("/plans", {"api": api, "query": query, "sort": sort, "limit": limit, "offset": offset}))

    def provider(self, slug: str, *, plans: Optional[str] = None) -> dict:
        """GET /providers/{slug}: one provider on each API it sells, with its rank there. plans: all (the default),
        best (its best plan on each API alone) or none (the ranks alone): a big provider's every plan is megabytes."""
        return json.loads(self.raw(f"/providers/{quote(slug, safe='')}", {"plans": plans}))

    def raw(self, path: str, params: Optional[Dict[str, Any]] = None) -> bytes:
        """One path of the API, its JSON answer's bytes as sent: from the cache when kept there, else called and kept."""
        query = urlencode([(key, str(value)) for key, value in (params or {}).items() if value is not None and value != ""])
        url = self.base_url + path + (f"?{query}" if query else "")
        key = f"datacircle:{VERSION}:{hashlib.sha256(url.encode()).hexdigest()}"
        if self.cache is not None:
            try:
                kept = self.cache.get(key)
            except Exception:  # a cache down never stops a call
                logger.warning("datacircle: the cache can't be read", exc_info=True)
                kept = None
            if isinstance(kept, bytes):
                return kept
        body = self._call(url)
        if self.cache is not None and self.cache_timeout:
            try:
                self.cache.set(key, body, self.cache_timeout)
            except Exception:  # as memcached refusing a value over its size
                logger.warning("datacircle: the cache didn't keep %s", url, exc_info=True)
        return body

    def _call(self, url: str) -> bytes:
        """Calls the API: its answer's bytes when it is a 200 of JSON. A 429 is waited for once, on the API's Retry-After,
        when the wait ends within the timeout; else it is raised at once with its Retry-After."""
        request = urllib.request.Request(url, headers={"Accept": "application/json", "Accept-Encoding": "gzip",
                                                       "User-Agent": USER_AGENT})
        deadline = time.monotonic() + self.timeout
        for attempt in range(2):
            try:
                with urllib.request.urlopen(request, timeout=max(deadline - time.monotonic(), 0.1)) as answer:
                    status, headers, raw = answer.status, answer.headers, answer.read()
            except urllib.error.HTTPError as error:
                status, headers = error.code, error.headers
                try:
                    raw = error.read()
                except OSError:
                    raw = b""
                finally:
                    error.close()
            except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
                if _timed_out(error):
                    raise DatacircleError(504, f"datacircle: no answer in {self.timeout:g} s") from error
                raise DatacircleError(502, f"datacircle: {getattr(error, 'reason', None) or error}") from error
            try:
                raw = _unpacked(raw, headers.get("Content-Encoding"))
            except (OSError, EOFError) as error:
                raise DatacircleError(502, "datacircle: an answer that won't unpack", status) from error
            if status != 429 or attempt == 1:
                break
            try:
                wait = int(headers.get("Retry-After", ""))
            except ValueError:
                wait = 60
            wait = wait if 1 <= wait <= 60 else 60
            if time.monotonic() + wait >= deadline:
                break
            time.sleep(wait)
        try:
            body = json.loads(raw)
        except ValueError:
            body = None
        if 400 <= status < 500:
            words = body.get("error") if isinstance(body, dict) else None
            raise DatacircleError(status, words if isinstance(words, str) and words else f"datacircle: {status}", status,
                                  body if isinstance(body, dict) else None,
                                  headers.get("Retry-After") if status == 429 else None)
        if status != 200 or body is None:
            raise DatacircleError(502, f"datacircle: {status}", status)
        return raw
