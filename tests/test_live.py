"""Live-lookup tests that need NO internet: CoinGecko's answers are faked.   python -m pytest -q tests/test_live.py"""
import json
import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from api.services import coingecko, predictor


def _history(days, vol_fn, seed=1):
    rng = np.random.default_rng(seed)
    end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    prices, vols, mcaps = [], [], []
    price = 1.0
    for i in range(days):
        t = int((end - timedelta(days=days - 1 - i)).timestamp() * 1000)
        price *= float(np.exp(rng.normal(0, 0.03)))
        prices.append([t, price]); vols.append([t, vol_fn(i, days, rng)]); mcaps.append([t, price * 5e7])
    return {"prices": prices, "total_volumes": vols, "market_caps": mcaps}


def healthy(i, n, rng):
    return 2e6 * float(rng.uniform(0.7, 1.3))


def collapsing(i, n, rng):                      # busy for 8 months, then ~0.2% of peak
    return 2e6 * float(rng.uniform(0.8, 1.2)) if i < n - 130 else 4e3 * float(rng.uniform(0.5, 1.5))


class FakeCG:
    def __init__(self, days=366, vol_fn=healthy, genesis="2019-05-01", status=200):
        self.days, self.vol_fn, self.genesis, self.status, self.calls = days, vol_fn, genesis, status, []

    def __call__(self, url, headers, timeout):
        self.calls.append(url)
        if self.status != 200:
            return self.status, b"{}"
        if "/search" in url:
            return 200, json.dumps({"coins": [{"id": "fakecoin", "name": "Fake Coin", "symbol": "fkc",
                                                "market_cap_rank": 77}]}).encode()
        if "market_chart" in url:
            return 200, json.dumps(_history(self.days, self.vol_fn)).encode()
        return 200, json.dumps({"name": "Fake Coin", "symbol": "fkc", "genesis_date": self.genesis}).encode()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    coingecko._cache.clear(); coingecko._calls.clear(); predictor._pred_cache.clear()
    monkeypatch.delenv("COINGECKO_MAX_CALLS_PER_MIN", raising=False)
    yield


def use(monkeypatch, fake):
    monkeypatch.setattr(coingecko, "_http", fake)
    return fake


def test_search_ids_have_cg_prefix(monkeypatch):
    use(monkeypatch, FakeCG())
    r = predictor.search_live("fake")
    assert r[0]["id"] == "cg:fakecoin" and r[0]["source"] == "live" and "FKC" in r[0]["name"]


def test_live_prediction_contract(monkeypatch):
    use(monkeypatch, FakeCG())
    p = predictor.predict("cg:fakecoin")
    for k in ("coin", "status", "risk_score", "zombie_probability", "why", "neighbors", "volume_series",
              "galaxy_xyz", "data_as_of", "source", "notes", "live_id"):
        assert k in p
    assert p["source"] == "live" and p["coin"] == "Fake Coin (FKC)" and p["live_id"] == "cg:fakecoin"
    assert 0 <= p["risk_score"] <= 100 and len(p["neighbors"]) == 5
    json.dumps(p, allow_nan=False)


def test_collapsed_coin_is_flagged_at_risk(monkeypatch):
    use(monkeypatch, FakeCG(vol_fn=collapsing))
    p = predictor.predict("cg:fakecoin")
    assert p["status"] == "At risk"
    assert any("1% of its peak" in w or "of its peak" in w for w in p["why"])


def test_healthy_coin_scores_lower_than_collapsed(monkeypatch):
    use(monkeypatch, FakeCG(vol_fn=healthy))
    a = predictor.predict("cg:fakecoin")["risk_score"]
    predictor._pred_cache.clear(); coingecko._cache.clear()
    use(monkeypatch, FakeCG(vol_fn=collapsing))
    assert a < predictor.predict("cg:fakecoin")["risk_score"]


def test_short_history_gives_readable_422(monkeypatch):
    use(monkeypatch, FakeCG(days=100))
    with pytest.raises(coingecko.LiveDataError) as e:
        predictor.predict("cg:fakecoin")
    assert e.value.status_code == 422 and "Cannot score" in e.value.message


def test_no_genesis_removes_misleading_young_reason(monkeypatch):
    use(monkeypatch, FakeCG(genesis=None, vol_fn=collapsing))
    p = predictor.predict("cg:fakecoin")
    assert not any(w.startswith("The coin is young") for w in p["why"])
    assert any("no start date" in n for n in p["notes"])


def test_genesis_date_sets_real_age(monkeypatch):
    fake = use(monkeypatch, FakeCG(genesis="2015-01-01", vol_fn=collapsing))
    p = predictor.predict("cg:fakecoin")
    assert not any(w.startswith("The coin is young") for w in p["why"])


def test_second_request_uses_cache(monkeypatch):
    fake = use(monkeypatch, FakeCG())
    predictor.predict("cg:fakecoin"); n = len(fake.calls)
    predictor.predict("cg:fakecoin"); coingecko.daily_history("fakecoin")
    assert n == 2 and len(fake.calls) == 2          # 1 info call + 1 history call, then nothing more


@pytest.mark.parametrize("code,status", [(429, 429), (404, 404), (403, 502), (500, 502)])
def test_http_errors_become_readable(monkeypatch, code, status):
    use(monkeypatch, FakeCG(status=code))
    with pytest.raises(coingecko.LiveDataError) as e:
        predictor.predict("cg:fakecoin")
    assert e.value.status_code == status and e.value.message


def test_no_internet(monkeypatch):
    import urllib.error

    def boom(url, headers, timeout):
        raise urllib.error.URLError("offline")
    monkeypatch.setattr(coingecko, "_http", boom)
    with pytest.raises(coingecko.LiveDataError) as e:
        coingecko.search("bitcoin")
    assert e.value.status_code == 503


@pytest.mark.parametrize("bad", ["cg:../etc/passwd", "cg:a b", "cg:", "cg:UPPER/slash", "cg:" + "x" * 200])
def test_bad_ids_are_rejected_before_any_request(monkeypatch, bad):
    fake = use(monkeypatch, FakeCG())
    with pytest.raises(coingecko.LiveDataError):
        predictor.predict(bad)
    assert fake.calls == []


def test_our_own_rate_limiter(monkeypatch):
    monkeypatch.setenv("COINGECKO_MAX_CALLS_PER_MIN", "3")
    use(monkeypatch, FakeCG())
    for q in ("aa", "bb", "cc"):
        coingecko.search(q)
    with pytest.raises(coingecko.LiveDataError) as e:
        coingecko.search("dd")
    assert e.value.status_code == 429


def test_api_key_is_sent_only_as_header(monkeypatch):
    seen = {}

    def spy(url, headers, timeout):
        seen["url"], seen["headers"] = url, headers
        return 200, b'{"coins": []}'
    monkeypatch.setattr(coingecko, "_http", spy)
    monkeypatch.setenv("COINGECKO_API_KEY", "SECRET123")
    coingecko.search("zz")
    assert seen["headers"].get("x-cg-demo-api-key") == "SECRET123" and "SECRET123" not in seen["url"]
    monkeypatch.delenv("COINGECKO_API_KEY")


def test_dataset_coin_still_works():
    assert predictor.predict("Bitcoin (BTC)")["source"] == "dataset"


def test_data_as_of_is_last_real_day(monkeypatch):
    use(monkeypatch, FakeCG())
    p = predictor.predict("cg:fakecoin")
    assert p["data_as_of"] == datetime.now(timezone.utc).date().isoformat()
