"""
predict_v3.py: the one file the backend needs (replaces predict.py and predict_v2.py).

Put this file AND features.py in  coin_check-project/src/
It reads only from                coin_check-project/models_v3/   (written by notebook 05)

Two ways to use it:

    from src.predict_v3 import search_coins, predict_coin, predict_from_history

    search_coins("doge")                    -> [{"id": "...", "name": "..."}]          coins in our dataset
    predict_coin("Dogecoin (DOGE)")         -> dict in the API-contract shape          source = "dataset"
    predict_from_history("Some Coin", df)   -> same dict, for a coin NOT in the data   source = "live"
         df = daily rows from CoinGecko with columns: date, close, volume, market_cap  (optional: high)
         about 7+ months of daily history are needed. Otherwise a ValueError with a readable reason is raised
         (the backend can show that message to the user).
"""
import json
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
import features as F  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models_v3"

_cache = {}


def _load():
    if _cache:
        return _cache
    cfg = json.load(open(MODELS / "config_v3.json"))
    _cache.update(
        cfg=cfg,
        models=joblib.load(MODELS / "risk_models.pkl"),
        cal=joblib.load(MODELS / "calibrator.pkl"),
        scaler=joblib.load(MODELS / "scaler_v3.pkl"),
        knn=joblib.load(MODELS / "knn_v3.pkl"),
        kmeans=joblib.load(MODELS / "kmeans_v3.pkl"),
        pca=joblib.load(MODELS / "pca_v3.pkl"),
        ref=np.load(MODELS / "score_reference.npy"),
        pool=pd.read_csv(MODELS / "neighbor_pool_v3.csv", parse_dates=["month"]),
        galaxy=pd.read_csv(MODELS / "galaxy_v3.csv").set_index("coin"),
        latest=pd.read_csv(MODELS / "coin_latest_v3.csv").set_index("market"),
        volume=pd.read_csv(MODELS / "volume_monthly.csv", parse_dates=["month"]),
        lo=pd.Series(cfg["clip_low"]), hi=pd.Series(cfg["clip_high"]),
    )
    return _cache


def search_coins(query, limit=10):
    c = _load()
    q = query.strip().lower()
    names = [n for n in c["latest"].index if q in n.lower()]
    return [{"id": n, "name": n} for n in sorted(names)[:limit]]


def _find(coin_id):
    c = _load()
    if coin_id in c["latest"].index:
        return coin_id
    hits = [n for n in c["latest"].index if coin_id.strip().lower() in n.lower()]
    if not hits:
        raise KeyError(f"coin not found: {coin_id}")
    return hits[0]


def _why(f, zombie_now):
    reasons = []
    if zombie_now:
        reasons.append("Volume has already stayed below 1% of its peak for 3 months in a row")
    reasons.append(f"Volume is {f['volume_vs_peak'] * 100:.1f}% of its peak")
    for pct, key in ((2, "below2_streak"), (5, "below5_streak"), (10, "below10_streak")):
        if f.get(key, 0) >= 2:
            reasons.append(f"Volume has been below {pct}% of its peak for {int(f[key])} months in a row")
            break
    if f["drawdown_from_ath"] > 0.7:
        reasons.append(f"Price is {f['drawdown_from_ath'] * 100:.0f}% below its high")
    if f["volume_trend_90d"] < -0.3:
        reasons.append("Trading volume has been falling over the last 3 months")
    if f.get("zero_days_90", 0) >= 5:
        reasons.append(f"{int(f['zero_days_90'])} days with zero trading volume in the last 3 months")
    if f["coin_age_days"] < 365:
        reasons.append("The coin is young (less than a year of history)")
    return reasons


def _score(feats, zombie_now, exclude_coin=None):
    """features dict -> everything the API needs except name, volume series and source."""
    c = _load()
    cfg = c["cfg"]
    X = pd.DataFrame([feats])[cfg["features"]].clip(c["lo"], c["hi"], axis=1)
    Xs = c["scaler"].transform(X)

    raw = float(np.mean([m.predict_proba(Xs)[0, 1] for m in c["models"]]))
    rl = np.log(np.clip(raw, 1e-4, 1 - 1e-4) / (1 - np.clip(raw, 1e-4, 1 - 1e-4)))
    p = float(c["cal"].predict_proba(np.array([[rl]]))[0, 1])

    if zombie_now or p >= cfg["at_risk_probability"]:
        status = "At risk"
    elif p >= cfg["declining_probability"]:
        status = "Declining"
    else:
        status = "Healthy"
    risk_score = int(round(np.searchsorted(c["ref"], p, side="right") / len(c["ref"]) * 100))

    feats_all = cfg["features"]
    pattern = None
    if status != "Healthy":
        pidx = [feats_all.index(k) for k in cfg["pattern_features"]]
        pattern = cfg["cluster_names"][str(int(c["kmeans"].predict(Xs[:, pidx])[0]))]

    nidx = [feats_all.index(k) for k in cfg["neighbor_features"]]
    # Look at many neighbours, then keep the 5 closest DIFFERENT coins. With only 8, a coin's own
    # earlier months (skipped below) could use up the list and leave fewer than 5 results.
    dist, idx = c["knn"].kneighbors(Xs[:, nidx], n_neighbors=60)
    neighbors, seen = [], set()
    for d, i in zip(dist[0], idx[0]):
        r = c["pool"].iloc[int(i)]
        if exclude_coin is not None and str(r["market"]) == exclude_coin:
            continue                     # a coin's own earlier months are not "similar coins"
        if str(r["market"]) in seen:
            continue                     # one row per similar coin
        seen.add(str(r["market"]))
        neighbors.append({
            "coin": str(r["market"]),
            "month": r["month"].strftime("%Y-%m"),
            "outcome": "Became zombie" if int(r["became_zombie_6m"]) == 1 else "Stayed active",
            "similarity": round(1.0 / (1.0 + float(d)), 3),
        })
        if len(neighbors) == 5:
            break

    xyz = c["pca"].transform(Xs)[0]
    return dict(status=status, risk_score=risk_score, p=p, pattern=pattern, neighbors=neighbors,
                galaxy=[float(xyz[0]), float(xyz[1]), float(xyz[2])],
                why=_why(feats, zombie_now))


def predict_coin(coin_id):
    c = _load()
    name = _find(coin_id)
    row = c["latest"].loc[name]
    feats = {k: float(row[k]) for k in c["cfg"]["features"]}
    zombie_now = bool(row["zombie_now"])
    out = _score(feats, zombie_now, exclude_coin=name)

    ms = c["volume"][c["volume"]["market"] == name].sort_values("month")
    volume_series = [[m.strftime("%Y-%m-%d"), float(v)] for m, v in zip(ms["month"], ms["vol"])]
    g = c["galaxy"].loc[name]
    return {
        "coin": name, "status": out["status"], "risk_score": out["risk_score"],
        "zombie_probability": round(out["p"], 3), "why": out["why"], "death_pattern": out["pattern"],
        "neighbors": out["neighbors"], "volume_series": volume_series,
        "galaxy_xyz": [float(g["x"]), float(g["y"]), float(g["z"])],
        "data_as_of": str(row["data_as_of"]), "source": "dataset",
    }


def predict_from_history(name, daily_df, known_first_date=None):
    """For a coin that is not in the dataset. See the note at the top of this file."""
    lf = F.live_features(daily_df, name=name, known_first_date=known_first_date)
    out = _score(lf["features"], lf["zombie_now"])
    m = lf["monthly"]
    volume_series = [[mm.strftime("%Y-%m-%d"), float(v)] for mm, v in zip(m["month"], m["vol"])]
    return {
        "coin": name, "status": out["status"], "risk_score": out["risk_score"],
        "zombie_probability": round(out["p"], 3), "why": out["why"], "death_pattern": out["pattern"],
        "neighbors": out["neighbors"], "volume_series": volume_series,
        "galaxy_xyz": out["galaxy"], "data_as_of": lf["data_as_of"], "source": "live",
    }


if __name__ == "__main__":
    q = sys.argv[1] if len(sys.argv) > 1 else _load()["latest"].index[0]
    res = predict_coin(q)
    res["volume_series"] = res["volume_series"][:3] + ["..."]
    print(json.dumps(res, indent=2))
