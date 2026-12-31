"""Company lookup: a SQLite cache in front of the data.gov.in API."""

import asyncio
import json
import logging
import math
import os
import sqlite3
from collections import deque
from collections.abc import Callable
from contextlib import closing, nullcontext
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Protocol

import httpx
from pydantic import AwareDatetime, BaseModel

from .models import CompanyRecord, RegistryResult, SourceFreshness

logger = logging.getLogger(__name__)

# httpx logs every URL at INFO, and data.gov.in takes the API key in the URL.
logging.getLogger("httpx").setLevel(logging.WARNING)

API_URL = "https://api.data.gov.in/resource/"
# data.gov.in leaves requests from the default agents of Python libraries unanswered
# until they time out, so say who we are.
USER_AGENT = "cin-checker/0.1 (+https://github.com/janviii09/cin-checker)"
DEFAULT_TTL_HOURS = "24"
DEFAULT_CACHE_PATH = "cin_cache.db"
ATTEMPT_TIMEOUT_SECONDS = 4.0
RETRY_DELAYS_SECONDS = (0.5, 1.0)  # so at most three attempts
TOTAL_TIMEOUT_SECONDS = 10.0
# For all visitors together, so that nobody can use up the API key's quota. It leaves
# room for one full bulk request.
MAX_CALLS_PER_MINUTE = 120
BATCH_CONCURRENCY = 5
BATCH_TIMEOUT_SECONDS = 30.0


class RegistryUnavailable(Exception):
    """The source could not answer, so nothing is known about the CIN."""


class RateLimited(RegistryUnavailable):
    """Further calls would fail too, so a batch should stop making them."""


class Batch:
    """Limits shared by all lookups of one bulk request. Create it in a coroutine.

    They apply only to calls to the source, so cached rows never wait for slow ones.
    """

    def __init__(
        self,
        concurrency: int = BATCH_CONCURRENCY,
        timeout: float = BATCH_TIMEOUT_SECONDS,
    ):
        self.slots = asyncio.Semaphore(concurrency)
        self.ends_at = asyncio.get_running_loop().time() + timeout
        self.rate_limited = False


class Registry(Protocol):
    async def lookup(self, cin: str, batch: Batch | None = None) -> RegistryResult:
        """Look up a canonical, well-formed CIN, or raise RegistryUnavailable."""
        ...


class UnconfiguredRegistry:
    """Used when the API key or resource ID is not set."""

    async def lookup(self, cin: str, batch: Batch | None = None) -> RegistryResult:
        raise RegistryUnavailable("DATAGOV_API_KEY or DATAGOV_RESOURCE_ID is not set")


# Cache


class CacheEntry(BaseModel):
    """`company` is None when the source confirmed that it has no record."""

    company: CompanyRecord | None
    snapshot_date: date | None
    fetched_at: AwareDatetime

    def to_result(self, *, stale: bool) -> RegistryResult:
        freshness = SourceFreshness(
            snapshot_date=self.snapshot_date, fetched_at=self.fetched_at, stale=stale
        )
        return RegistryResult(company=self.company, freshness=freshness)


class CompanyCache:
    """A broken cache is logged and skipped, so it never fails a lookup."""

    def __init__(self, path: str | Path):
        self._path = path

    def get(self, cin: str) -> CacheEntry | None:
        try:
            with closing(self._connect()) as db:
                row = db.execute(
                    "SELECT record_json, fetched_at FROM company_cache WHERE cin = ?",
                    (cin,),
                ).fetchone()
            if row is None:
                return None
            return CacheEntry(**json.loads(row[0]), fetched_at=row[1])
        except (sqlite3.Error, ValueError, TypeError) as exc:
            logger.warning("could not read the cache: %s", type(exc).__name__)
            return None

    def put(self, cin: str, entry: CacheEntry) -> None:
        record_json = entry.model_dump_json(exclude={"fetched_at"})
        try:
            with closing(self._connect()) as db, db:
                db.execute(
                    "INSERT OR REPLACE INTO company_cache VALUES (?, ?, ?)",
                    (cin, record_json, entry.fetched_at.isoformat()),
                )
        except sqlite3.Error as exc:
            logger.warning("could not write the cache: %s", type(exc).__name__)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self._path)
        try:
            db.execute(
                "CREATE TABLE IF NOT EXISTS company_cache ("
                "cin TEXT PRIMARY KEY, record_json TEXT NOT NULL, "
                "fetched_at TEXT NOT NULL)"
            )
        except sqlite3.Error:
            db.close()
            raise
        return db


# data.gov.in adapter. Only this section knows the source's field names. They come
# from two public clients of the dataset, not from official documentation:
# https://github.com/retiredbatmanforsale/mca-company-lookup-poc
# https://github.com/shrinivas-sn/india-company-master-api


def _text(value: Any) -> str | None:
    text = str(value).strip() if value is not None else ""
    return None if text.upper() in ("", "NA") else text


def _date(value: Any) -> date | None:
    text = _text(value) or ""
    for date_format in ("%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(text[:10], date_format).date()
        except ValueError:
            continue
    return None


def _amount(value: Any) -> Decimal | None:
    try:
        amount = Decimal(_text(value) or "")
    except InvalidOperation:
        return None
    return amount if amount.is_finite() else None


def _normalize(record: dict[str, Any]) -> CompanyRecord:
    return CompanyRecord(
        name=_text(record.get("CompanyName")),
        status=_text(record.get("CompanyStatus")),
        registration_date=_date(record.get("CompanyRegistrationdate_date")),
        registered_address=_text(record.get("Registered_Office_Address")),
        authorized_capital=_amount(record.get("AuthorizedCapital")),
        paid_up_capital=_amount(record.get("PaidupCapital")),
    )


def _parse_company(payload: dict[str, Any], cin: str) -> CompanyRecord | None:
    """Return the company, or None only if the source clearly has no record."""
    records = payload.get("records")
    if payload.get("status") == "error" or not isinstance(records, list):
        raise RegistryUnavailable("data.gov.in returned an error or unknown format")
    if not records:
        if str(payload.get("total")) != "0":
            raise RegistryUnavailable("data.gov.in returned an incomplete response")
        return None
    record = records[0]
    # If the source ignored our filter, this would be some other company.
    if not isinstance(record, dict) or _text(record.get("CIN")) != cin:
        raise RegistryUnavailable("data.gov.in returned a record for another CIN")
    return _normalize(record)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class DataGovRegistry:
    def __init__(
        self,
        api_key: str,
        resource_id: str,
        cache: CompanyCache,
        ttl: timedelta,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        retry_delays: tuple[float, ...] = RETRY_DELAYS_SECONDS,
        total_timeout: float = TOTAL_TIMEOUT_SECONDS,
        max_calls_per_minute: int = MAX_CALLS_PER_MINUTE,
        now: Callable[[], datetime] = _utc_now,
    ):
        self._api_key = api_key
        self._resource_id = resource_id
        self._cache = cache
        self._ttl = ttl
        self._transport = transport
        self._retry_delays = retry_delays
        self._total_timeout = total_timeout
        self._now = now
        self._max_calls = max_calls_per_minute
        self._recent_calls: deque[datetime] = deque()

    async def lookup(self, cin: str, batch: Batch | None = None) -> RegistryResult:
        cached = await asyncio.to_thread(self._cache.get, cin)
        if cached and self._now() - cached.fetched_at < self._ttl:
            return cached.to_result(stale=False)
        try:
            entry = await self._fetch(cin, batch)
        except RegistryUnavailable as exc:
            if cached is None:
                raise
            logger.warning("serving a stale cache entry: %s", exc)
            return cached.to_result(stale=True)
        await asyncio.to_thread(self._cache.put, cin, entry)
        return entry.to_result(stale=False)

    async def _fetch(self, cin: str, batch: Batch | None) -> CacheEntry:
        try:
            # The lookup's own timeout starts only once it has a slot.
            async with (
                asyncio.timeout_at(batch.ends_at if batch else None),
                batch.slots if batch else nullcontext(),
                asyncio.timeout(self._total_timeout),
            ):
                if batch and batch.rate_limited:
                    raise RegistryUnavailable("rate limited earlier in this batch")
                response = await self._request(cin)
        except RateLimited:
            if batch:
                batch.rate_limited = True
            raise
        except TimeoutError:
            raise RegistryUnavailable("data.gov.in took too long") from None
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            raise RegistryUnavailable("data.gov.in did not return a JSON object")
        return CacheEntry(
            company=_parse_company(payload, cin),
            snapshot_date=_date(payload.get("updated_date")),
            fetched_at=self._now(),
        )

    def _count_call(self) -> None:
        now = self._now()
        while self._recent_calls and now - self._recent_calls[0] >= timedelta(minutes=1):
            self._recent_calls.popleft()
        if len(self._recent_calls) >= self._max_calls:
            raise RateLimited("our own limit on calls per minute was reached")
        self._recent_calls.append(now)

    async def _request(self, cin: str) -> httpx.Response:
        params = {
            "api-key": self._api_key,
            "format": "json",
            "limit": 1,
            "filters[CIN]": cin,
        }
        async with httpx.AsyncClient(
            transport=self._transport,
            timeout=ATTEMPT_TIMEOUT_SECONDS,
            headers={"User-Agent": USER_AGENT},
        ) as client:
            for delay in (*self._retry_delays, None):
                self._count_call()
                try:
                    response = await client.get(
                        API_URL + self._resource_id, params=params
                    )
                except httpx.RequestError as exc:
                    problem = type(exc).__name__
                else:
                    if response.status_code == 200:
                        return response
                    # Retrying a 429 would only use up more of the quota.
                    if response.status_code == 429:
                        raise RateLimited("data.gov.in rate limit reached (HTTP 429)")
                    problem = f"HTTP {response.status_code}"
                    # Retrying cannot fix a bad key or a bad request.
                    if response.status_code < 500:
                        break
                if delay is not None:
                    logger.warning("data.gov.in: %s, trying again", problem)
                    await asyncio.sleep(delay)
        raise RegistryUnavailable(f"data.gov.in request failed: {problem}")


def registry_from_env() -> Registry:
    raw_ttl = os.getenv("CACHE_TTL_HOURS", "").strip() or DEFAULT_TTL_HOURS
    try:
        ttl_hours = float(raw_ttl)
    except ValueError:
        ttl_hours = math.nan
    if not 0 < ttl_hours < math.inf:
        raise ValueError(f"CACHE_TTL_HOURS must be a positive number, got {raw_ttl!r}")

    api_key = os.getenv("DATAGOV_API_KEY", "").strip()
    resource_id = os.getenv("DATAGOV_RESOURCE_ID", "").strip()
    if not api_key or not resource_id:
        logger.warning(
            "DATAGOV_API_KEY or DATAGOV_RESOURCE_ID is not set, so every lookup will "
            "be LOOKUP_UNAVAILABLE"
        )
        return UnconfiguredRegistry()
    cache_path = os.getenv("CACHE_DB_PATH", "").strip() or DEFAULT_CACHE_PATH
    return DataGovRegistry(
        api_key, resource_id, CompanyCache(cache_path), timedelta(hours=ttl_hours)
    )
