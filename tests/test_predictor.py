"""Run from the project root:  python -m pytest -q"""
import json
import math

import pytest

from api.services import predictor

KEYS = {"coin", "status", "risk_score", "zombie_probability", "why", "death_pattern",
        "neighbors", "volume_series", "galaxy_xyz", "data_as_of", "source", "disclaimer"}


def test_search_prefix_first():
    r = predictor.search("doge")
    assert r and r[0]["id"].lower().startswith("doge")


def test_search_empty():
    assert predictor.search("") == [] and predictor.search("   ") == []


def test_predict_contract():
    p = predictor.predict("Bitcoin (BTC)")
    assert KEYS <= set(p)
    assert p["status"] in ("Healthy", "Declining", "At risk")
    assert 0 <= p["risk_score"] <= 100 and 0 <= p["zombie_probability"] <= 1
    assert len(p["neighbors"]) == 5 and len(p["galaxy_xyz"]) == 3


def test_predict_unknown():
    with pytest.raises(predictor.CoinNotFound):
        predictor.predict("zzz-no-such-coin")


def test_every_coin_serialises_to_strict_json():
    """JSON cannot hold NaN/inf: a bad value would crash the API for that coin."""
    for c in predictor.load()["latest"].index:
        json.dumps(predictor.predict(c), allow_nan=False)


def test_status_counts_match_status_doc():
    assert predictor.info()["status_counts"] == {"Healthy": 604, "At risk": 96, "Declining": 37}


def test_galaxy():
    g = predictor.galaxy()
    assert len(g) == 737 and all(math.isfinite(v) for p in g for v in p["xyz"])


def test_model_lab():
    m = predictor.model_lab()
    (tn, fp), (fn, tp) = m["confusion_matrix"]
    assert tn + fp + fn + tp == 1000
    assert abs(tp / (tp + fn) - m["recall"]) < 0.02 and abs(tp / (tp + fp) - m["precision"]) < 0.02
    assert m["headline_2017"]["model"].startswith("Random forest")
    assert m["baseline"]["accuracy"] > m["accuracy"]          # the "accuracy is misleading" point
    json.dumps(m, allow_nan=False)


def test_chart_whitelist():
    assert predictor.chart_path("rolling_comparison") is not None
    assert predictor.chart_path("risk_models.pkl") is None
