"""Job tests (no internet needed).   python -m pytest -q tests/test_jobs.py
The full retrain test needs the real data and takes about a minute: set RUN_SLOW=1 to include it."""
import json
import os
from pathlib import Path

import pandas as pd
import pytest

from api.services import coingecko, predictor
from jobs import refresh_data
from tests.test_live import FakeCG, _history, collapsing, healthy


class FakeMarkets(FakeCG):
    def __call__(self, url, headers, timeout):
        if "/coins/markets" in url:
            self.calls.append(url)
            return 200, json.dumps([{"id": f"fakecoin{i}", "name": f"Fake {i}", "symbol": f"f{i}",
                                      "market_cap_rank": i} for i in (1, 2, 3)]).encode()
        if "market_chart" in url and "fakecoin3" in url:       # one coin has too little history
            self.calls.append(url)
            return 200, json.dumps(_history(60, healthy)).encode()
        return super().__call__(url, headers, timeout)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    coingecko._cache.clear(); coingecko._calls.clear(); predictor._pred_cache.clear()
    monkeypatch.setenv("COINGECKO_MAX_CALLS_PER_MIN", "1000")
    yield


def test_refresh_scores_coins_and_writes_files(monkeypatch, tmp_path):
    monkeypatch.setattr(coingecko, "_http", FakeMarkets(vol_fn=collapsing))
    s = refresh_data.run(top=3, delay=0, data_dir=tmp_path / "live", models_dir=tmp_path / "models", wait=0, log=lambda *_: None)
    assert s["coins_requested"] == 3 and s["coins_scored"] == 2 and s["coins_skipped"] == 1
    assert sum(s["status_counts"].values()) == 2
    scores = pd.read_csv(tmp_path / "live" / "live_scores.csv")
    assert len(scores) == 2 and {"id", "status", "risk_score", "data_as_of"} <= set(scores.columns)
    assert (tmp_path / "live" / "daily" / "fakecoin1.csv").exists()
    summary = json.loads((tmp_path / "models" / "live_refresh.json").read_text())
    assert summary["coins_scored"] == 2 and "refreshed_at" in summary
    log = json.loads((tmp_path / "models" / "job_log.json").read_text())
    assert log[-1]["job"] == "refresh_data" and log[-1]["ok"] is True


def test_append_days_merges_without_duplicates(tmp_path):
    f = tmp_path / "c.csv"
    a = pd.DataFrame({"date": pd.to_datetime(["2026-01-01", "2026-01-02"]), "close": [1.0, 2.0], "volume": [5, 6], "market_cap": [9, 9]})
    b = pd.DataFrame({"date": pd.to_datetime(["2026-01-02", "2026-01-03"]), "close": [2.5, 3.0], "volume": [6, 7], "market_cap": [9, 9]})
    assert refresh_data.append_days(f, a) == 2
    assert refresh_data.append_days(f, b) == 3
    d = pd.read_csv(f)
    assert d["close"].tolist() == [1.0, 2.5, 3.0]                 # newer value wins for the repeated day


def test_retry_waits_then_succeeds():
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise coingecko.LiveDataError("slow down", 429)
        return "ok"
    assert refresh_data.with_retry(flaky, wait=0, log=lambda *_: None) == "ok" and len(calls) == 3


def test_retry_does_not_hide_other_errors():
    def bad():
        raise coingecko.LiveDataError("no such coin", 404)
    with pytest.raises(coingecko.LiveDataError):
        refresh_data.with_retry(bad, wait=0, log=lambda *_: None)


def test_reload_and_model_lab_show_pipeline_fields():
    assert predictor.reload()["coins_in_dataset"] == 737
    m = predictor.model_lab()
    assert "live_refresh" in m and isinstance(m["job_log"], list)


@pytest.mark.skipif(not os.environ.get("RUN_SLOW"), reason="set RUN_SLOW=1 (needs data/processed/prices_clean.csv)")
def test_retrain_reproduces_saved_models(tmp_path):
    from jobs import retrain
    root = Path(__file__).resolve().parents[1]
    prices = root / "data" / "processed" / "prices_clean.csv"
    if not prices.exists():
        pytest.skip("no training data")
    metrics, _ = retrain.train(prices, tmp_path, log=lambda *_: None)
    saved = json.load(open(root / "models_v3" / "metrics_v3.json"))
    assert metrics["status_counts"] == saved["status_counts"]
    assert metrics["final_cutoffs"] == saved["final_cutoffs"]
    new, old = pd.read_csv(tmp_path / "coin_latest_v3.csv"), pd.read_csv(root / "models_v3" / "coin_latest_v3.csv")
    assert (new["status"] == old["status"]).all()
    assert retrain.safety_checks(metrics, tmp_path / "coin_latest_v3.csv", root / "models_v3" / "metrics_v3.json") == []
