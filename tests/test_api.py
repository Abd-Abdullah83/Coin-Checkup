"""
End-to-end tests of the real HTTP API (routes, validation, limits, CORS, the page).
Needs the dev libraries:   pip install -r requirements-dev.txt     then   python -m pytest -q tests/test_api.py
CoinGecko is faked, so no internet is needed.
"""
import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient  # noqa: E402

from api import main  # noqa: E402
from api.services import coingecko, predictor  # noqa: E402
from api.services.ratelimit import Limiter  # noqa: E402
from tests.test_live import FakeCG, collapsing  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(main.app) as c:          # "with" runs the start-up that loads the models
        yield c


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    coingecko._cache.clear(); coingecko._calls.clear(); predictor._pred_cache.clear()
    monkeypatch.setattr(main, "live_limiter", Limiter(1000, 60))
    monkeypatch.setattr(main, "chat_limiter", Limiter(1000, 60))
    monkeypatch.setattr(coingecko, "_http", FakeCG(vol_fn=collapsing))
    monkeypatch.delenv("ADMIN_TOKEN", raising=False)


def test_health(client):
    d = client.get("/health").json()
    assert d["coins_in_dataset"] == 737 and "live_lookup" in d


def test_search_and_validation(client):
    assert any(c["id"] == "Dogecoin (DOGE)" for c in client.get("/coins", params={"query": "doge"}).json())
    assert client.get("/coins", params={"query": ""}).json() == []
    assert client.get("/coins", params={"query": "x", "limit": 0}).status_code == 422
    assert client.get("/coins", params={"query": "x" * 61}).status_code == 422


def test_predict_contract(client):
    r = client.post("/predict", json={"coin_id": "Bitcoin (BTC)"})
    d = r.json()
    assert r.status_code == 200 and d["status"] == "Healthy" and d["source"] == "dataset" and len(d["neighbors"]) == 5


def test_predict_errors(client):
    assert client.post("/predict", json={"coin_id": "No Such Coin"}).status_code == 404
    assert client.post("/predict", json={}).status_code == 422
    assert client.post("/predict", json={"coin_id": ""}).status_code == 422
    assert client.post("/predict", json={"coin_id": "x" * 101}).status_code == 422
    assert client.post("/predict", json={"coin_id": "cg:../etc"}).status_code == 404


def test_galaxy_chat_and_model_lab(client):
    assert len(client.get("/galaxy").json()) == 737
    r = client.post("/chat", json={"message": "why is it risky?", "coin_id": "BriaCoin (BRIA)"}).json()
    assert "At risk" in r["reply"] and r["suggestions"]
    assert "can't tell you whether to buy" in client.post("/chat", json={"message": "should I buy?"}).json()["reply"]
    assert client.post("/chat", json={"message": ""}).status_code == 422
    m = client.get("/model-lab").json()
    assert sum(map(sum, m["confusion_matrix"])) == 1000 and "job_log" in m


def test_charts_are_whitelisted(client):
    r = client.get("/model-lab/chart/rolling_comparison")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get("/model-lab/chart/risk_models.pkl").status_code == 404
    assert client.get("/model-lab/chart/..%2Fconfig_v3.json").status_code == 404


def test_live_lookup_with_fake_coingecko(client):
    s = client.get("/coins", params={"query": "fake", "live": "true"}).json()
    assert s[0]["id"] == "cg:fakecoin"
    d = client.post("/predict", json={"coin_id": "cg:fakecoin"}).json()
    assert d["source"] == "live" and d["status"] == "At risk" and d["notes"]


def test_per_visitor_limit_on_live_calls(client, monkeypatch):
    monkeypatch.setattr(main, "live_limiter", Limiter(2, 60))
    codes = [client.post("/predict", json={"coin_id": "cg:fakecoin"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    r = client.post("/predict", json={"coin_id": "cg:fakecoin"})
    assert r.status_code == 429 and "Retry-After" in r.headers
    assert client.post("/predict", json={"coin_id": "Bitcoin (BTC)"}).status_code == 200      # dataset calls are never limited


def test_admin_reload(client, monkeypatch):
    assert client.post("/admin/reload").status_code == 403                                   # no token configured
    monkeypatch.setenv("ADMIN_TOKEN", "s3cret")
    assert client.post("/admin/reload", headers={"X-Admin-Token": "nope"}).status_code == 403
    r = client.post("/admin/reload", headers={"X-Admin-Token": "s3cret"})
    assert r.status_code == 200 and r.json()["coins_in_dataset"] == 737


def test_cors_and_page(client):
    r = client.get("/health", headers={"Origin": "https://example.com"})
    assert r.headers.get("access-control-allow-origin") in ("*", "https://example.com")
    page = client.get("/")
    assert page.status_code == 200 and "Coin" in page.text and "app.js" in page.text
