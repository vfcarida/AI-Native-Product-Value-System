"""VCR.py v1-compatible async ``httpx`` transport, sanitizer, and rate limiter (W2-02).

Speaks the standard VCR.py YAML v1 cassette schema (``version: 1``, ``interactions: [...]``)
natively over ``httpx.AsyncBaseTransport`` so both unary JSON calls and async SSE streaming
responses replay deterministically at ``$0`` with zero monkey-patching fragility.

Record modes (controlled via ``VCR_RECORD_MODE`` env var or constructor argument):
- ``none`` (default in replay / CI): strict offline replay; raises ``CassetteMissError``
  on missing cassette or unmatched interaction without issuing any network traffic.
- ``once``: replays existing cassette; records to disk via live ``httpx.AsyncHTTPTransport``
  only when the cassette file does not yet exist.
- ``new_episodes``: replays matched interactions and records unmatched ones against live APIs.
- ``all``: forwards every request live and overwrites the cassette cleanly.

If ``vcrpy`` is installed, :func:`build_vcr_instance` also exposes a configured ``vcr.VCR``
object sharing the exact same cassette directory and secret-header filter list.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal, TypeVar
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
import yaml

from product_value_system.adapters.model_adapter import RateLimitError

RecordMode = Literal["none", "once", "new_episodes", "all"]
T = TypeVar("T")

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CASSETTE_DIR = REPO_ROOT / "tests" / "cassettes"
DEFAULT_HASHES_PATH = DEFAULT_CASSETTE_DIR / ".hashes.json"

SENSITIVE_HEADERS: frozenset[str] = frozenset(
    {
        "authorization",
        "api-key",
        "x-api-key",
        "x-goog-api-key",
        "proxy-authorization",
        "cookie",
        "set-cookie",
        "x-auth-token",
    }
)
SENSITIVE_QUERY_PARAMS: frozenset[str] = frozenset({"key", "api_key", "apikey", "access_token"})
SENSITIVE_BODY_KEYS: frozenset[str] = frozenset({"api_key", "apikey", "access_token", "secret"})

# Provider default replay credentials (clearly non-live placeholders; never hit real APIs)
REPLAY_API_KEYS: dict[str, str] = {
    "openai": "replay-openai-placeholder-key",
    "anthropic": "replay-anthropic-placeholder-key",
    "gemini": "replay-gemini-placeholder-key",
}

_PROVIDER_KEY_ENVS: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
}

_SECRET_SUB_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"Bearer\s+[A-Za-z0-9._\-]{8,}", re.IGNORECASE), "Bearer REDACTED"),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}\b"), "REDACTED_ANTHROPIC_KEY"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{24,}\b"), "REDACTED_OPENAI_KEY"),
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}\b"), "REDACTED_GOOGLE_KEY"),
)

_HTTP_REASONS: dict[int, str] = {
    200: "OK",
    201: "Created",
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    408: "Request Timeout",
    422: "Unprocessable Entity",
    429: "Too Many Requests",
    500: "Internal Server Error",
    502: "Bad Gateway",
    503: "Service Unavailable",
    529: "Overloaded",
}

DEFAULT_MATCH_ON: tuple[str, ...] = ("method", "scheme", "host", "port", "path", "query")


class CassetteMissError(RuntimeError):
    """Raised when no recorded VCR cassette or matching interaction exists in replay mode."""


def get_record_mode(default: RecordMode = "none") -> RecordMode:
    """Resolve validated ``VCR_RECORD_MODE`` environment variable."""
    raw = os.environ.get("VCR_RECORD_MODE", default).strip().lower()
    if raw in {"none", "once", "new_episodes", "all"}:
        return raw  # type: ignore[return-value]
    raise ValueError(
        f"Invalid VCR_RECORD_MODE={raw!r}. Expected one of: none, once, new_episodes, all."
    )


def get_vcr_config(cassette_dir: str | Path = DEFAULT_CASSETTE_DIR) -> dict[str, Any]:
    """Return canonical VCR.py configuration dictionary (W2-02 Interface Contract IC1)."""
    return {
        "cassette_library_dir": str(cassette_dir),
        "record_mode": get_record_mode("once"),
        "match_on": list(DEFAULT_MATCH_ON),
        "filter_headers": sorted(SENSITIVE_HEADERS),
        "filter_query_parameters": sorted(SENSITIVE_QUERY_PARAMS),
        "filter_post_data_parameters": sorted(SENSITIVE_BODY_KEYS),
    }


def build_vcr_instance(cassette_dir: str | Path = DEFAULT_CASSETTE_DIR) -> Any:
    """Construct a real ``vcr.VCR`` instance when optional ``vcrpy`` extra is installed."""
    import vcr

    return vcr.VCR(**get_vcr_config(cassette_dir))


def resolve_provider_api_key(provider: str, *, mode: RecordMode, cassette_exists: bool) -> str:
    """Return live provider API key when recording, or benign placeholder during replay.

    Raises ``LookupError`` if live recording is required and no env var is populated.
    """
    env_vars = _PROVIDER_KEY_ENVS[provider]
    for var in env_vars:
        val = os.environ.get(var, "").strip()
        if val:
            return val
    needs_live = mode == "all" or (mode == "once" and not cassette_exists)
    if needs_live:
        raise LookupError(
            f"Live VCR recording (mode={mode!r}) requires {' or '.join(env_vars)} to be set"
        )
    return REPLAY_API_KEYS[provider]


def sanitize_uri(uri: str) -> str:
    """Redact sensitive query parameters from a recorded request URI."""
    parts = urlsplit(uri)
    if not parts.query:
        return uri
    filtered = [
        (k, "REDACTED" if k.lower() in SENSITIVE_QUERY_PARAMS else v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(filtered), parts.fragment))


def sanitize_headers(headers: dict[str, list[str]]) -> dict[str, list[str]]:
    """Replace sensitive HTTP header values with ``['REDACTED']``."""
    cleaned: dict[str, list[str]] = {}
    for key, values in sorted(headers.items()):
        if key.lower() in SENSITIVE_HEADERS:
            cleaned[key] = ["REDACTED"]
        else:
            cleaned[key] = [sanitize_body_text(v) for v in values]
    return cleaned


def _redact_json_obj(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: ("REDACTED" if k.lower() in SENSITIVE_BODY_KEYS else _redact_json_obj(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_redact_json_obj(item) for item in obj]
    if isinstance(obj, str):
        return sanitize_body_text(obj)
    return obj


def sanitize_body_text(text: str) -> str:
    """Scrub secret keys and bearer tokens from text or JSON cassette payloads."""
    if not text:
        return text
    stripped = text.strip()
    if stripped.startswith("{") and stripped.endswith("}"):
        try:
            parsed = json.loads(stripped)
            return json.dumps(_redact_json_obj(parsed), ensure_ascii=False)
        except json.JSONDecodeError:
            pass
    redacted = text
    for pattern, replacement in _SECRET_SUB_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


def _request_key(method: str, uri: str, match_on: tuple[str, ...]) -> tuple[str, ...]:
    parts = urlsplit(sanitize_uri(uri))
    default_port = "443" if parts.scheme == "https" else "80"
    port = str(parts.port or default_port)
    fields: dict[str, str] = {
        "method": method.upper(),
        "scheme": parts.scheme.lower(),
        "host": (parts.hostname or "").lower(),
        "port": port,
        "path": parts.path,
        "query": parts.query,
    }
    return tuple(fields.get(token, "") for token in match_on)


def compute_cassette_sha256(path: str | Path) -> str:
    """Compute cross-OS LF-normalized SHA-256 hex digest of a YAML cassette."""
    data = Path(path).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def build_cassette_hashes(cassette_dir: str | Path = DEFAULT_CASSETTE_DIR) -> dict[str, str]:
    """Return sorted mapping of ``{filename: sha256}`` for all YAML cassettes."""
    root = Path(cassette_dir)
    return {p.name: compute_cassette_sha256(p) for p in sorted(root.glob("*.yaml"))}


def write_cassette_hashes(
    cassette_dir: str | Path = DEFAULT_CASSETTE_DIR,
    hashes_path: str | Path = DEFAULT_HASHES_PATH,
) -> dict[str, str]:
    """Persist ``.hashes.json`` checksum lock for all YAML cassettes."""
    hashes = build_cassette_hashes(cassette_dir)
    target = Path(hashes_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(hashes, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return hashes


class AsyncTokenBucketRateLimiter:
    """Cooperative async rate limiter respecting provider QPM quotas during live recording."""

    PROVIDER_DEFAULT_QPM: dict[str, float] = {
        "openai": 60.0,
        "anthropic": 100.0,
        "gemini": 50.0,
    }

    def __init__(self, queries_per_minute: float = 60.0) -> None:
        if queries_per_minute <= 0:
            raise ValueError("queries_per_minute must be positive")
        self._min_interval = 60.0 / float(queries_per_minute)
        self._last_call = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> float:
        """Wait if necessary to enforce the configured interval; returns slept seconds."""
        async with self._lock:
            now = time.monotonic()
            wait = self._min_interval - (now - self._last_call)
            if self._last_call > 0.0 and wait > 0.0:
                await asyncio.sleep(wait)
                self._last_call = time.monotonic()
                return wait
            self._last_call = now
            return 0.0


async def call_with_rate_limit_retry(
    operation: Callable[[], Awaitable[T]],
    *,
    max_attempts: int = 3,
    base_delay_sec: float = 0.05,
) -> T:
    """Retry an async adapter call with capped exponential backoff on ``RateLimitError``."""
    if max_attempts < 1:
        raise ValueError("max_attempts must be >= 1")
    for attempt in range(max_attempts):
        try:
            return await operation()
        except RateLimitError:
            if attempt >= max_attempts - 1:
                raise
            await asyncio.sleep(base_delay_sec * (2**attempt))
    raise AssertionError("unreachable")


class _ChunkedAsyncByteStream(httpx.AsyncByteStream):
    """Yields SSE payloads line-by-line so async streaming tests exercise incremental delivery."""

    def __init__(self, payload: bytes, *, chunk_lines: bool = False) -> None:
        self._payload = payload
        self._chunk_lines = chunk_lines

    async def __aiter__(self) -> Any:
        if self._chunk_lines:
            for line in self._payload.splitlines(keepends=True):
                yield line
        elif self._payload:
            yield self._payload


class VCRCassetteTransport(httpx.AsyncBaseTransport):
    """``httpx.AsyncBaseTransport`` recording and replaying VCR.py v1 YAML cassettes."""

    def __init__(
        self,
        cassette_path: str | Path,
        *,
        record_mode: RecordMode | None = None,
        match_on: tuple[str, ...] = DEFAULT_MATCH_ON,
        repeat_last: bool = False,
        simulated_delay_sec: float = 0.0,
        rate_limiter: AsyncTokenBucketRateLimiter | None = None,
        live_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.cassette_path = Path(cassette_path)
        self.record_mode: RecordMode = (
            record_mode if record_mode is not None else get_record_mode("none")
        )
        self.match_on = match_on
        self.repeat_last = repeat_last
        self.simulated_delay_sec = max(0.0, float(simulated_delay_sec))
        self.rate_limiter = rate_limiter
        self._live_transport = live_transport
        self._owns_live_transport = False
        self._lock = asyncio.Lock()
        self.recorded_requests: list[dict[str, Any]] = []
        self._interactions: list[dict[str, Any]] = []
        self._consumed: list[bool] = []
        self._metadata: dict[str, Any] = {}
        self._dirty = False
        self._load()

    def _load(self) -> None:
        if self.record_mode == "all" or not self.cassette_path.is_file():
            self._interactions = []
            self._consumed = []
            self._metadata = {}
            return
        raw = yaml.safe_load(self.cassette_path.read_text(encoding="utf-8")) or {}
        interactions = raw.get("interactions") or []
        if not isinstance(interactions, list):
            raise ValueError(f"Invalid cassette format (interactions list): {self.cassette_path}")
        self._interactions = interactions
        self._consumed = [False] * len(interactions)
        meta = raw.get("metadata")
        self._metadata = dict(meta) if isinstance(meta, dict) else {}

    @property
    def metadata(self) -> dict[str, Any]:
        """Return optional cassette metadata block (e.g. ``recording_source``)."""
        return dict(self._metadata)

    @property
    def is_live_recording(self) -> bool:
        """True if this transport is permitted to issue outbound live HTTP requests."""
        return self.record_mode == "all" or (
            self.record_mode in {"once", "new_episodes"} and not self.cassette_path.is_file()
        )

    def _find_match(self, req_key: tuple[str, ...]) -> dict[str, Any] | None:
        last_matching: dict[str, Any] | None = None
        for idx, item in enumerate(self._interactions):
            req = item.get("request", {})
            key = _request_key(str(req.get("method", "")), str(req.get("uri", "")), self.match_on)
            if key == req_key:
                last_matching = item
                if not self._consumed[idx]:
                    self._consumed[idx] = True
                    return item
        if self.repeat_last and last_matching is not None:
            return last_matching
        return None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Replay a matching cassette response or forward live and persist sanitized YAML."""
        body_bytes = await request.aread()
        body_text = body_bytes.decode("utf-8", errors="replace")
        raw_headers: dict[str, list[str]] = {}
        for k, v in request.headers.multi_items():
            raw_headers.setdefault(k, []).append(v)

        self.recorded_requests.append(
            {
                "method": request.method.upper(),
                "uri": sanitize_uri(str(request.url)),
                "path": request.url.path,
                "query": request.url.query.decode("utf-8", errors="replace"),
                "headers": {k.lower(): v for k, v in request.headers.items()},
                "body": body_text,
            }
        )

        if self.simulated_delay_sec > 0.0:
            timeout_read = request.extensions.get("timeout", {}).get("read")
            if isinstance(timeout_read, (int, float)) and timeout_read < self.simulated_delay_sec:
                await asyncio.sleep(float(timeout_read))
                raise httpx.ReadTimeout(
                    f"Simulated read timeout after {timeout_read}s", request=request
                )
            await asyncio.sleep(self.simulated_delay_sec)

        req_key = _request_key(request.method, str(request.url), self.match_on)
        async with self._lock:
            matched = None if self.record_mode == "all" else self._find_match(req_key)

        if matched is not None:
            return self._build_httpx_response(matched["response"], request)

        can_record = (
            self.record_mode == "all"
            or self.record_mode == "new_episodes"
            or (self.record_mode == "once" and not self.cassette_path.is_file())
        )
        if not can_record:
            raise CassetteMissError(
                f"No matching VCR interaction in {self.cassette_path} "
                f"for {request.method} {sanitize_uri(str(request.url))} "
                f"(record_mode={self.record_mode!r})"
            )

        if self.rate_limiter is not None:
            await self.rate_limiter.acquire()

        if self._live_transport is None:
            self._live_transport = httpx.AsyncHTTPTransport()
            self._owns_live_transport = True

        live_resp = await self._live_transport.handle_async_request(request)
        resp_bytes = await live_resp.aread()
        await live_resp.aclose()

        resp_headers: dict[str, list[str]] = {}
        for k, v in live_resp.headers.multi_items():
            resp_headers.setdefault(k, []).append(v)

        resp_text = sanitize_body_text(resp_bytes.decode("utf-8", errors="replace"))
        recorded_response: dict[str, Any] = {
            "body": {"string": resp_text},
            "headers": sanitize_headers(resp_headers),
            "status": {
                "code": live_resp.status_code,
                "message": _HTTP_REASONS.get(live_resp.status_code, "OK"),
            },
        }
        interaction: dict[str, Any] = {
            "request": {
                "body": {"string": sanitize_body_text(body_text)} if body_text else None,
                "headers": sanitize_headers(raw_headers),
                "method": request.method.upper(),
                "uri": sanitize_uri(str(request.url)),
            },
            "response": recorded_response,
        }
        async with self._lock:
            self._interactions.append(interaction)
            self._consumed.append(True)
            self._metadata["recording_source"] = "live_recording"
            self._dirty = True
            self.save()

        return self._build_httpx_response(recorded_response, request)

    @staticmethod
    def _build_httpx_response(
        recorded_resp: dict[str, Any], request: httpx.Request
    ) -> httpx.Response:
        status_code = int((recorded_resp.get("status") or {}).get("code", 200))
        headers_dict = recorded_resp.get("headers") or {}
        flat_headers: list[tuple[str, str]] = []
        content_type = ""
        for key, vals in headers_dict.items():
            items = vals if isinstance(vals, list) else [vals]
            for val in items:
                val_str = str(val)
                if key.lower() == "content-type":
                    content_type = val_str.lower()
                flat_headers.append((str(key), val_str))
        body_obj = recorded_resp.get("body") or {}
        body_str = str(body_obj.get("string", "")) if isinstance(body_obj, dict) else str(body_obj)
        payload = body_str.encode("utf-8")
        is_sse = "text/event-stream" in content_type
        return httpx.Response(
            status_code=status_code,
            headers=flat_headers,
            stream=_ChunkedAsyncByteStream(payload, chunk_lines=is_sse),
            request=request,
        )

    def save(self) -> None:
        """Write current interactions as VCR.py v1 YAML with deterministic formatting."""
        self.cassette_path.parent.mkdir(parents=True, exist_ok=True)
        doc: dict[str, Any] = {
            "version": 1,
            "metadata": self._metadata or {"recording_source": "live_recording"},
            "interactions": self._interactions,
        }
        dumped = yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100)
        self.cassette_path.write_text(dumped, encoding="utf-8", newline="\n")
        self._dirty = False

    async def aclose(self) -> None:
        """Flush dirty cassette buffer and close owned upstream HTTP transport."""
        if self._dirty:
            self.save()
        if self._owns_live_transport and self._live_transport is not None:
            await self._live_transport.aclose()


class TimeoutInjectingTransport(httpx.AsyncBaseTransport):
    """Deterministically triggers ``httpx.ReadTimeout`` respecting the request's timeout budget."""

    def __init__(self, delay_sec: float = 0.05) -> None:
        self.delay_sec = delay_sec

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(min(self.delay_sec, 0.02))
        raise httpx.ReadTimeout("timed out waiting for upstream LLM provider", request=request)
