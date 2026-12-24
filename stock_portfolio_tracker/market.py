"""Market data through Anakin Wire.

A wire call is asynchronous: POST a task, get a poll URL back, poll until the
job is completed or failed. Results are cached for an hour, so visitors share them
and the UI doesn't re-trigger slow scrapes on every rerun. Failures are remembered for one
minute, so a broken feed doesn't slow every click but is tried again soon.
"""
from __future__ import annotations

import os
import time
from datetime import date, timedelta

import httpx

from stock_portfolio_tracker import limits

BASE = "https://anakin.io"
CACHE_TTL_S = 3600
FAILURE_TTL_S = 60
_cache: dict[tuple, tuple[float, object]] = {}
_failures: dict[tuple, tuple[float, str]] = {}


class MarketDataError(RuntimeError):
    pass


def call_wire(action_id: str, params: dict | None = None) -> object:
    key = os.getenv("ANAKIN_API_KEY")
    if not key:
        raise MarketDataError("ANAKIN_API_KEY is not set")

    cache_key = (action_id, tuple(sorted((params or {}).items())))
    hit = _cache.get(cache_key)
    if hit and time.time() - hit[0] < CACHE_TTL_S:
        return hit[1]
    failure = _failures.get(cache_key)
    if failure and time.time() - failure[0] < FAILURE_TTL_S:
        raise MarketDataError(failure[1])

    over_limit = limits.FEEDS.take("everyone")
    if over_limit:
        raise MarketDataError(over_limit)

    try:
        result = _run_task(action_id, params or {}, key)
    except MarketDataError as exc:
        _failures[cache_key] = (time.time(), str(exc))
        raise
    _cache[cache_key] = (time.time(), result)
    return result


def _run_task(action_id: str, params: dict, key: str, timeout_s: float = 40, poll_every_s: float = 2) -> object:
    with httpx.Client(timeout=20) as client:
        job = _request(client, "POST", "/v1/wire/task", key, {"action_id": action_id, "params": params})
        if "poll_url" not in job:
            return job.get("data", job)

        deadline = time.time() + timeout_s
        while time.time() < deadline:
            time.sleep(poll_every_s)
            status = _request(client, "GET", job["poll_url"], key)
            if status.get("status") == "completed":
                result = status.get("data", {})
                if isinstance(result, dict) and "data" in result:
                    result = result["data"]
                return result
            if status.get("status") == "failed":
                raise MarketDataError(f"{action_id}: job failed")
    raise MarketDataError(f"{action_id}: timed out after {timeout_s:.0f}s")


def _request(client: httpx.Client, method: str, path: str, key: str, body: dict | None = None) -> dict:
    """Send one request and return its JSON object. Any problem becomes a MarketDataError."""
    try:
        resp = client.request(method, f"{BASE}{path}", headers={"X-API-Key": key}, json=body)
        resp.raise_for_status()
        reply = resp.json()
    except httpx.HTTPStatusError as exc:
        raise MarketDataError(f"the market data service returned HTTP {exc.response.status_code}") from exc
    except httpx.HTTPError as exc:
        raise MarketDataError(f"could not reach the market data service ({type(exc).__name__})") from exc
    except ValueError as exc:
        raise MarketDataError("the market data service sent a reply that is not JSON") from exc
    if not isinstance(reply, dict):
        raise MarketDataError("the market data service sent an unexpected reply")
    return reply


def headlines(limit: int = 8) -> list[str]:
    data = call_wire("mc_news")
    if isinstance(data, dict):
        data = data.get("news") or data.get("articles") or data.get("data") or []
    if not isinstance(data, list):
        raise MarketDataError("the news feed sent an unexpected reply")
    titles = [i.get("title") or i.get("headline") for i in data if isinstance(i, dict)]
    return [t for t in titles if t][:limit]


def ipos() -> object:
    return call_wire("mc_ipo")


def market_breadth() -> object:
    return call_wire("et_advance_decline")


def week52_highs() -> object:
    return call_wire("nse_52week_highlow")


def forex_reserves() -> object:
    today = date.today()
    return call_wire("act_data_rbi_org_in_foreign_exchange_reserves", {
        "fx_component": "TR",
        "currency_code": "USD",
        "from_date": f"{today - timedelta(days=365)} 00:00:00",
        "to_date": f"{today} 00:00:00",
        "frequency": "Weekly",
    })


def company_announcements(symbol: str) -> object:
    return call_wire("scr_company_documents", {"company": symbol, "consolidated": True})
