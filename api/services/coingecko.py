"""
coingecko.py: live data from the CoinGecko API (Phase 4).

What it does
  search(query)        -> coins matching a name or symbol (ids look like "cg:solana")
  coin_info(id)        -> name, symbol and genesis date (the coin's real start date)
  daily_history(id)    -> DataFrame(date, close, volume, market_cap): the last 365 days, one row per day

Safety features
  * Free plan limits: about 1 year of history, limited calls per minute. We cache every answer
    (search 1 h, coin info 24 h, history 6 h) and also count our own calls (default max 25 per minute).
  * Every failure becomes a LiveDataError with a plain-English message and an HTTP status code.
  * The API key is read from the environment variable COINGECKO_API_KEY (or from a .env file in the
    project root). It is never written into the code or sent anywhere except to CoinGecko.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://api.coingecko.com/api/v3"
PREFIX = "cg:"
TTL = {"search": 3600, "info": 86400, "history": 6 * 3600}
_ID_OK = re.compile(r"^[a-z0-9][a-z0-9._-]{0,99}$")


def _load_env_file():
    """Tiny .env reader (so you do not need an extra library). Lines look like  NAME=value"""
    path = ROOT / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env_file()


class LiveDataError(Exception):
    """A problem with live data. `message` is safe to show to the user."""

    def __init__(self, message, status_code=502):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def api_key():
    return os.environ.get("COINGECKO_API_KEY", "").strip()


def status():
    return {"enabled": True, "api_key_set": bool(api_key()), "cached_items": len(_cache),
            "max_calls_per_minute": _max_calls()}


# ---------------------------------------------------------------- cache and rate limit
_cache = {}
_calls = deque()
_lock = threading.Lock()


def _max_calls():
    try:
        return max(1, int(os.environ.get("COINGECKO_MAX_CALLS_PER_MIN", "25")))
    except ValueError:
        return 25


def _cached(key, ttl, fn):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    value = fn()                      # errors are not cached
    with _lock:
        _cache[key] = (time.time(), value)
    return value


def _rate_limit():
    now = time.time()
    with _lock:
        while _calls and now - _calls[0] > 60:
            _calls.popleft()
        if len(_calls) >= _max_calls():
            wait = int(60 - (now - _calls[0])) + 1
            raise LiveDataError(f"Too many live lookups in the last minute. Try again in about {wait} seconds.", 429)
        _calls.append(now)


# ---------------------------------------------------------------- HTTP
def _http(url, headers, timeout):
    """Returns (status_code, body_bytes). Network problems raise URLError / OSError."""
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _get_json(path, params):
    _rate_limit()
    url = BASE + path + "?" + urllib.parse.urlencode(params)
    headers = {"accept": "application/json", "User-Agent": "coin-checkup/0.4"}
    if api_key():
        headers["x-cg-demo-api-key"] = api_key()
    try:
        code, body = _http(url, headers, 15)
    except (urllib.error.URLError, OSError):       # includes timeouts and no internet
        raise LiveDataError("Could not reach CoinGecko (no internet, or CoinGecko is down). Try again later.", 503) from None
    if code == 200:
        try:
            return json.loads(body)
        except ValueError:
            raise LiveDataError("CoinGecko sent an answer we could not read.", 502) from None
    if code == 404:
        raise LiveDataError("CoinGecko has no data for that coin.", 404)
    if code == 429:
        raise LiveDataError("CoinGecko's free-plan limit was reached. Wait a minute and try again.", 429)
    if code in (401, 403):
        raise LiveDataError("CoinGecko rejected the API key. Check COINGECKO_API_KEY in your .env file.", 502)
    raise LiveDataError(f"CoinGecko returned an error ({code}).", 502)


def _check_id(cg_id):
    cg_id = (cg_id or "").strip().lower()
    if cg_id.startswith(PREFIX):
        cg_id = cg_id[len(PREFIX):]
    if not _ID_OK.match(cg_id):
        raise LiveDataError("That is not a valid CoinGecko coin id (example: 'solana').", 404)
    return cg_id


# ---------------------------------------------------------------- public functions
def search(query, limit=8):
    q = (query or "").strip().lower()
    if len(q) < 2:
        return []

    def fetch():
        d = _get_json("/search", {"query": q})
        return [{"id": PREFIX + c["id"],
                 "name": f"{c['name']} ({str(c.get('symbol', '')).upper()})",
                 "status": "", "source": "live", "rank": c.get("market_cap_rank")}
                for c in (d.get("coins") or [])]

    return _cached(("search", q), TTL["search"], fetch)[:limit]


def top_coins(n=200):
    """The n biggest coins by market cap (one call, max 250). Used by the weekly refresh job."""
    n = max(1, min(int(n), 250))

    def fetch():
        d = _get_json("/coins/markets", {"vs_currency": "usd", "order": "market_cap_desc", "per_page": n,
                                         "page": 1, "sparkline": "false"})
        return [{"id": c["id"], "name": c.get("name") or c["id"], "symbol": str(c.get("symbol") or "").upper(),
                 "rank": c.get("market_cap_rank")} for c in d if c.get("id")]

    return _cached(("top", n), TTL["search"], fetch)


def coin_info(cg_id):
    cg_id = _check_id(cg_id)

    def fetch():
        d = _get_json("/coins/" + urllib.parse.quote(cg_id),
                      {"localization": "false", "tickers": "false", "market_data": "false",
                       "community_data": "false", "developer_data": "false", "sparkline": "false"})
        return {"id": cg_id, "name": d.get("name") or cg_id, "symbol": str(d.get("symbol") or "").upper(),
                "genesis": d.get("genesis_date") or None}

    return _cached(("info", cg_id), TTL["info"], fetch)


def _by_day(pairs):
    out = {}
    for ts, val in pairs or []:
        if val is not None:
            out[datetime.fromtimestamp(ts / 1000, timezone.utc).date()] = float(val)   # last value of a day wins
    return out


def daily_history(cg_id):
    cg_id = _check_id(cg_id)

    def fetch():
        d = _get_json("/coins/" + urllib.parse.quote(cg_id) + "/market_chart",
                      {"vs_currency": "usd", "days": "365", "interval": "daily"})
        price, vol, mcap = _by_day(d.get("prices")), _by_day(d.get("total_volumes")), _by_day(d.get("market_caps"))
        if not price:
            raise LiveDataError("CoinGecko returned no price history for this coin.", 422)
        return pd.DataFrame([{"date": pd.Timestamp(day), "close": price[day],
                              "volume": vol.get(day), "market_cap": mcap.get(day)} for day in sorted(price)])

    return _cached(("history", cg_id), TTL["history"], fetch).copy()
