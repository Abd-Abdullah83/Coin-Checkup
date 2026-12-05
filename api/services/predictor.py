"""
predictor.py: the only file in the API that talks to the model code in src/predict_v3.py.

Why a wrapper?  main.py stays small, and later phases (live CoinGecko lookup, caching)
plug in here without touching the routes.
"""
import copy
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
MODELS = ROOT / "models_v3"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import predict_v3 as P  # noqa: E402  (src/predict_v3.py)
from api.services import coingecko  # noqa: E402

DISCLAIMER = "Activity patterns only. Not investment advice."


class CoinNotFound(KeyError):
    """Raised when a coin id is not in the dataset."""


_galaxy_cache = []


def load():
    """Load every model file once (called at API start-up)."""
    c = P._load()
    if not _galaxy_cache:
        g, lat = c["galaxy"], c["latest"]
        for coin, r in g.iterrows():
            _galaxy_cache.append({
                "coin": coin,
                "xyz": [float(r["x"]), float(r["y"]), float(r["z"])],
                "status": str(r["status"]),
                "risk_score": int(r["risk_score"]),
            })
    return c


def reload():
    """Forget everything that was loaded and read the model files again (after jobs/retrain.py --promote)."""
    P._cache.clear()
    _galaxy_cache.clear()
    _pred_cache.clear()
    load()
    return info()


def _read_json(name, default):
    try:
        return json.load(open(MODELS / name))
    except (OSError, ValueError):
        return default


def info():
    c = load()
    latest = c["latest"]
    try:
        metrics = json.load(open(MODELS / "metrics_v3.json"))
    except OSError:
        metrics = {}
    import sklearn
    return {
        "status": "ok",
        "coins_in_dataset": int(len(latest)),
        "status_counts": {k: int(v) for k, v in latest["status"].value_counts().items()},
        "data_as_of": str(latest["data_as_of"].max()),
        "last_trained": metrics.get("last_trained"),
        "model": c["cfg"].get("model_family"),
        "sklearn_version": sklearn.__version__,
    }


def search(query, limit=10):
    """Coins whose name contains the query. Names that START with it come first."""
    q = (query or "").strip().lower()
    if not q:
        return []
    latest = load()["latest"]
    starts, contains = [], []
    for name in latest.index:
        n = name.lower()
        if n.startswith(q):
            starts.append(name)
        elif q in n:
            contains.append(name)
    names = (sorted(starts) + sorted(contains))[:limit]
    return [{"id": n, "name": n, "status": str(latest.loc[n, "status"]), "source": "dataset"} for n in names]


def search_live(query, limit=8):
    """Coins from CoinGecko (ids look like 'cg:solana'). May raise coingecko.LiveDataError."""
    return coingecko.search(query, limit)


_pred_cache = {}
LIVE_TTL = 3600


def predict_live(cg_id):
    """Verdict for a coin that is NOT in the dataset, from CoinGecko data. Always marked experimental."""
    cg_id = coingecko._check_id(cg_id)
    hit = _pred_cache.get(cg_id)
    if hit and time.time() - hit[0] < LIVE_TTL:
        return copy.deepcopy(hit[1])

    load()
    info = coingecko.coin_info(cg_id)
    df = coingecko.daily_history(cg_id)
    name = f"{info['name']} ({info['symbol']})" if info["symbol"] else info["name"]
    try:
        out = P.predict_from_history(name, df, known_first_date=info["genesis"])
    except ValueError as e:                       # too young / not enough history: readable reason
        raise coingecko.LiveDataError(f"Cannot score {name}: {e}.", 422) from None

    notes = ["Experimental: this coin is not in our 2013-2018 training data, and accuracy has not been "
             "tested on today's market."]
    if info["genesis"]:
        notes.append("Coin age comes from CoinGecko's start date. Peak volume is measured over the last 12 months only.")
    else:
        notes.append("CoinGecko gives no start date for this coin, so age and peak volume are measured from the "
                     "last 12 months only.")
        out["why"] = [w for w in out["why"] if not w.startswith("The coin is young")]
    out["data_as_of"] = str(df["date"].max().date())     # the last real day, not the end of that month
    out.update(live_id=PREFIX_LIVE + cg_id, notes=notes, disclaimer=DISCLAIMER, history_days=int(len(df)))
    _pred_cache[cg_id] = (time.time(), copy.deepcopy(out))
    return out


PREFIX_LIVE = coingecko.PREFIX


def predict(coin_id):
    """Verdict for one coin in the PRD API-contract shape. 'cg:<id>' means live data, anything else the dataset."""
    if (coin_id or "").strip().lower().startswith(PREFIX_LIVE):
        return predict_live(coin_id.strip())
    load()
    try:
        out = P.predict_coin(coin_id)
    except KeyError as e:
        raise CoinNotFound(str(e).strip("'\"")) from None
    out["disclaimer"] = DISCLAIMER
    return out


def galaxy():
    load()
    return _galaxy_cache


# ---------------------------------------------------------------- Model Lab (Phase 2)
CHARTS = {  # whitelist: only these two images can be downloaded, never the .pkl files
    "rolling_comparison": MODELS / "rolling_comparison.png",
    "feature_importance": MODELS / "feature_importance_v3.png",
}


def chart_path(name):
    p = CHARTS.get(name)
    return p if p is not None and p.exists() else None


def _confusion_per_1000(base_rate, cut):
    """Rebuild a confusion matrix from the saved numbers (notebook 05 did not save one).
    Per 1,000 coin-months of the 2017 test:  [[TN, FP], [FN, TP]]."""
    pos = 1000 * base_rate
    flagged = 1000 * cut["flagged_share"]
    tp = cut["recall"] * pos
    fp = flagged - tp
    fn = pos - tp
    tn = 1000 - tp - fp - fn
    return [[round(tn), round(fp)], [round(fn), round(tp)]]


def model_lab():
    cfg = load()["cfg"]
    m = json.load(open(MODELS / "metrics_v3.json"))
    base = m["calibration_check_on_F3"]["actual_rate"]
    cuts = m["cutoff_check_on_F3"]
    risk = cuts["At risk (>= cut-off)"]
    (tn, fp), (fn, tp) = _confusion_per_1000(base, risk)

    avg = [{"model": k, **v} for k, v in m["rolling_tests_average"].items()]
    avg.sort(key=lambda r: r["precision_top10"], reverse=True)
    f3 = [r for r in m["rolling_tests_by_fold"] if r["fold"].startswith("F3")]
    f3.sort(key=lambda r: r["precision_top10"], reverse=True)
    headline = next((r for r in f3 if r["model"].startswith("Random forest")), None)

    return {
        "model": "Random forest (16 features), calibrated",
        "last_trained": m.get("last_trained"),
        "trained_through": cfg.get("trained_through"),
        "horizon_months": cfg.get("horizon_months"),
        "zombie_rule": cfg.get("zombie_rule"),
        "test_year": "2017 (trained only on earlier months, 7-month gap)",
        # PRD contract keys
        "confusion_matrix": [[tn, fp], [fn, tp]],
        "precision": risk["precision"],
        "recall": risk["recall"],
        # extras
        "confusion_labels": {"rows": ["Really not a zombie", "Really became a zombie"],
                             "cols": ["Predicted: fine", "Predicted: At risk"]},
        "confusion_note": "Per 1,000 coin-months of the 2017 test, rebuilt from the saved precision, "
                          "recall and flagged share (notebook 05 did not save a confusion matrix).",
        "accuracy": round((tn + tp) / 1000, 3),
        "baseline": {"name": "Always says 'not a zombie'", "accuracy": round(1 - base, 3),
                     "precision": None, "recall": 0.0},
        "base_rate": base,
        "accuracy_warning": "The baseline has HIGHER accuracy than the model, which is why we report "
                            "precision and recall instead of accuracy.",
        "cutoffs_tested_on_2017": cuts,
        "cutoffs_used_in_app": m["final_cutoffs"],
        "cutoffs_note": "The 2017 check used cut-offs of 0.20 and 0.06; the app uses 0.23 and 0.13 "
                        "(chosen afterwards), so the real numbers are close to, but not exactly, these.",
        "headline_2017": headline,
        "models_2017": f3,
        "models_rolling_average": avg,
        "status_counts": m["status_counts"],
        "charts": {k: f"/model-lab/chart/{k}" for k in CHARTS},
        # Phase 5: what the scheduled jobs have done
        "live_refresh": _read_json("live_refresh.json", None),
        "job_log": _read_json("job_log.json", [])[-6:][::-1],
    }
