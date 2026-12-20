"""Shared HTTP plumbing for every external data adapter.

Handles: timeouts, retries with exponential backoff (network errors, 429, 5xx),
``Retry-After``, per-host throttling, a bounded on-disk response cache, typed
errors and redaction of credentials from anything that is logged.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

log = logging.getLogger("fine.integrations")

DEFAULT_UA = "FinE-AI/1.0 (local research demo)"
HOST_MIN_INTERVAL = {  # seconds between requests to the same host (politeness / fair-access policies)
    "www.sec.gov": 0.15, "data.sec.gov": 0.15, "eodhd.com": 0.3, "api.tiingo.com": 0.5,
    "www.alphavantage.co": 1.0, "fred.stlouisfed.org": 2.0, "api.stlouisfed.org": 0.6, "api.bls.gov": 1.0,
}
_SECRET_PARAMS = re.compile(r"(?i)(api_token|apikey|api_key|token|key|access_token)=([^&\s]+)")


class ProviderError(Exception):
    kind = "provider_error"

    def __init__(self, message: str, provider: str = "", retryable: bool = False, status: int | None = None):
        super().__init__(message)
        self.message, self.provider, self.retryable, self.status = message, provider, retryable, status

    def to_dict(self) -> dict:
        return {"kind": self.kind, "provider": self.provider, "message": self.message, "status": self.status}


class MissingCredentials(ProviderError):
    kind = "missing_credentials"


class NotEntitled(ProviderError):
    kind = "not_entitled"


class RateLimited(ProviderError):
    kind = "rate_limited"


class ProviderUnavailable(ProviderError):
    kind = "unavailable"


class InvalidResponse(ProviderError):
    kind = "invalid_response"


def redact_url(url: str) -> str:
    return _SECRET_PARAMS.sub(lambda m: f"{m.group(1)}=***", url or "")


class HttpClient:
    def __init__(self, timeout: int = 30, max_retries: int = 3, backoff: float = 1.5, cache_dir: str | None = None,
                 cache_max_files: int = 400, user_agent: str = DEFAULT_UA, session: requests.Session | None = None,
                 sleep=time.sleep):
        self.timeout, self.max_retries, self.backoff = timeout, max_retries, backoff
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.cache_max_files = cache_max_files
        self.user_agent = user_agent
        self.session = session or requests.Session()
        self.sleep = sleep
        self._last_call: dict = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------- caching
    def _cache_path(self, key: str) -> Path | None:
        if not self.cache_dir:
            return None
        return self.cache_dir / (hashlib.sha256(key.encode()).hexdigest()[:40] + ".json")

    def _cache_get(self, key: str, ttl: int):
        path = self._cache_path(key)
        if not path or not ttl or not path.exists():
            return None
        if time.time() - path.stat().st_mtime > ttl:
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            return payload["body"], {"cached": True, "fetched_at": payload.get("fetched_at"), "status": 200}
        except (OSError, ValueError, KeyError):
            return None

    def _cache_put(self, key: str, body: str) -> None:
        path = self._cache_path(key)
        if not path:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "body": body}),
                            encoding="utf-8")
            files = sorted(path.parent.glob("*.json"), key=lambda p: p.stat().st_mtime)
            for old in files[: max(0, len(files) - self.cache_max_files)]:  # bounded cache (LRU by mtime)
                old.unlink(missing_ok=True)
        except OSError as exc:
            log.warning("cache write failed: %s", exc)

    # ----------------------------------------------------------- throttling
    def _throttle(self, host: str) -> None:
        gap = HOST_MIN_INTERVAL.get(host, 0.0)
        if not gap:
            return
        with self._lock:
            wait = self._last_call.get(host, 0.0) + gap - time.monotonic()
            if wait > 0:
                self.sleep(wait)
            self._last_call[host] = time.monotonic()

    # -------------------------------------------------------------- request
    def request(self, url: str, *, method: str = "GET", params: dict | None = None, headers: dict | None = None,
                json_body=None, expect: str = "text", cache_ttl: int = 0, provider: str = "",
                timeout: int | None = None, retries: int | None = None):
        """Return (body, meta). ``expect`` is 'text', 'json' or 'bytes' (bytes are never cached)."""
        prepared = requests.Request(method, url, params=params).prepare()
        key = f"{method} {prepared.url} {json.dumps(json_body, sort_keys=True) if json_body else ''}"
        if expect != "bytes" and cache_ttl:
            hit = self._cache_get(key, cache_ttl)
            if hit:
                body, meta = hit
                return (self._decode(body, expect, provider), meta)
        host = urlparse(prepared.url).netloc
        hdrs = {"User-Agent": self.user_agent, "Accept": "*/*"}
        hdrs.update(headers or {})
        attempt = 0
        safe_url = redact_url(prepared.url)
        while True:
            attempt += 1
            self._throttle(host)
            try:
                resp = self.session.request(method, url, params=params, headers=hdrs, json=json_body,
                                            timeout=timeout or self.timeout)
            except requests.Timeout:
                err: ProviderError = ProviderUnavailable(f"Timed out contacting {host}", provider, True)
            except requests.ConnectionError as exc:
                err = ProviderUnavailable(f"Network error contacting {host}: {type(exc).__name__}", provider, True)
            else:
                status = resp.status_code
                if status == 200:
                    if expect == "bytes":
                        return resp.content, {"cached": False, "status": 200}
                    text = resp.text
                    data = self._decode(text, expect, provider)
                    if cache_ttl:
                        self._cache_put(key, text)
                    return data, {"cached": False, "status": 200,
                                  "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
                snippet = (resp.text or "")[:200].replace("\n", " ")
                if status == 429:
                    err = RateLimited(f"{host} rate limit reached (HTTP 429)", provider, True, status)
                    retry_after = resp.headers.get("Retry-After")
                    if retry_after and retry_after.isdigit() and attempt <= (self.max_retries if retries is None else retries):
                        self.sleep(min(int(retry_after), 30))
                elif status in (401,):
                    err = MissingCredentials(f"{host} rejected the credentials (HTTP 401)", provider, False, status)
                elif status == 403:
                    err = NotEntitled(f"{host} refused access (HTTP 403): {snippet}", provider, False, status)
                elif status == 404:
                    err = InvalidResponse(f"{host} returned HTTP 404 (unknown symbol or endpoint)", provider, False, status)
                elif status >= 500:
                    err = ProviderUnavailable(f"{host} server error (HTTP {status})", provider, True, status)
                else:
                    err = ProviderError(f"{host} returned HTTP {status}: {snippet}", provider, False, status)
            max_r = self.max_retries if retries is None else retries
            if not err.retryable or attempt > max_r:
                log.warning("provider request failed: %s %s -> %s", method, safe_url, err.message)
                raise err
            self.sleep(min(self.backoff ** attempt, 20))

    @staticmethod
    def _decode(body: str, expect: str, provider: str):
        if expect == "json":
            try:
                return json.loads(body)
            except ValueError:
                raise InvalidResponse("Provider returned malformed JSON", provider)
        return body

    def download(self, url: str, dest: Path, provider: str = "", expected_md5: str | None = None,
                 chunk_size: int = 1 << 20, progress=None) -> dict:
        """Stream a large file to disk (constant memory) and verify its checksum."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        md5, sha = hashlib.md5(), hashlib.sha256()
        size = 0
        try:
            with self.session.get(url, headers={"User-Agent": self.user_agent}, stream=True, timeout=self.timeout) as r:
                if r.status_code != 200:
                    raise ProviderUnavailable(f"Download failed with HTTP {r.status_code}", provider, False, r.status_code)
                with open(tmp, "wb") as fh:
                    for block in r.iter_content(chunk_size):
                        fh.write(block)
                        md5.update(block)
                        sha.update(block)
                        size += len(block)
                        if progress:
                            progress(size)
        except requests.RequestException as exc:
            tmp.unlink(missing_ok=True)
            raise ProviderUnavailable(f"Download interrupted: {type(exc).__name__}", provider, True)
        if expected_md5 and md5.hexdigest() != expected_md5:
            tmp.unlink(missing_ok=True)
            raise InvalidResponse(f"Checksum mismatch (expected md5 {expected_md5}, got {md5.hexdigest()})", provider)
        os.replace(tmp, dest)
        return {"path": str(dest), "bytes": size, "md5": md5.hexdigest(), "sha256": sha.hexdigest()}
