"""
predict.py: hands the trained models to the backend (FastAPI).

Put this file in  coin_check-project/src/predict.py
It reads from      coin_check-project/models/          (written by notebook 03)
              and  coin_check-project/data/processed/  (written by notebook 02)

Usage from the backend:
    from src.predict import predict_coin, search_coins
    search_coins("doge")          -> [{"id": "...", "name": "..."}, ...]      (for GET /coins)
    predict_coin("Dogecoin (DOGE)")  -> dict in the shape of the API contract  (for POST /predict)
"""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
PROCESSED = ROOT / "data" / "processed"

_cache = {}


def _load():
    if _cache:
        return _cache
    cfg = json.load(open(MODELS / "model_config.json"))
    _cache.update(
        cfg=cfg,
        scaler=joblib.load(MODELS / "scaler.pkl"),
        knn=joblib.load(MODELS / "knn.pkl"),
        lr=joblib.load(MODELS / "logreg.pkl"),
        kmeans=joblib.load(MODELS / "kmeans.pkl"),
        pool=pd.read_csv(MODELS / "neighbor_pool.csv", parse_dates=["month"]),
        galaxy=pd.read_csv(MODELS / "galaxy.csv").set_index("coin"),
        latest=pd.read_csv(PROCESSED / "coin_latest_features.csv").set_index("market"),
        monthly=pd.read_csv(PROCESSED / "monthly_volume.csv", parse_dates=["month"]),
        lo=pd.Series(cfg["clip_low"]),
        hi=pd.Series(cfg["clip_high"]),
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
    if f["drawdown_from_ath"] > 0.7:
        reasons.append(f"Price is {f['drawdown_from_ath'] * 100:.0f}% below its high")
    if f["volume_trend_90d"] < -0.3:
        reasons.append("Trading volume has been falling over the last 3 months")
    if f["coin_age_days"] < 365:
        reasons.append("The coin is young (less than a year of history)")
    return reasons


def predict_coin(coin_id):
    c = _load()
    cfg = c["cfg"]
    feats = cfg["features"]
    name = _find(coin_id)
    row = c["latest"].loc[name]
    f = {k: float(row[k]) for k in feats}
    zombie_now = bool(row["zombie_now"])

    X = pd.DataFrame([f])[feats].clip(c["lo"], c["hi"], axis=1)
    Xs = c["scaler"].transform(X)

    p_lr = float(c["lr"].predict_proba(Xs)[0, 1])
    p_knn = float(c["knn"].predict_proba(Xs)[0, 1])

    if zombie_now or p_knn >= cfg["knn_threshold"]:
        status = "At risk"
    elif p_lr >= cfg["lr_threshold"]:
        status = "Declining"
    else:
        status = "Healthy"

    pattern = None
    if status != "Healthy":
        pattern = cfg["cluster_names"][str(int(c["kmeans"].predict(Xs)[0]))]

    dist, idx = c["knn"].kneighbors(Xs, n_neighbors=5)
    neighbors = []
    for d, i in zip(dist[0], idx[0]):
        r = c["pool"].iloc[int(i)]
        neighbors.append({
            "coin": str(r["market"]),
            "month": r["month"].strftime("%Y-%m"),
            "outcome": "Became zombie" if int(r["became_zombie_6m"]) == 1 else "Stayed active",
            "similarity": round(1.0 / (1.0 + float(d)), 3),
        })

    ms = c["monthly"]
    ms = ms[ms["market"] == name].sort_values("month")
    volume_series = [[m.strftime("%Y-%m-%d"), float(v)] for m, v in zip(ms["month"], ms["vol"])]

    g = c["galaxy"].loc[name]
    return {
        "coin": name,
        "status": status,
        "risk_score": int(round(p_lr * 100)),
        "zombie_probability": round(p_lr, 3),
        "why": _why(f, zombie_now),
        "death_pattern": pattern,
        "neighbors": neighbors,
        "volume_series": volume_series,
        "galaxy_xyz": [float(g["x"]), float(g["y"]), float(g["z"])],
        "data_as_of": str(row["data_as_of"]),
        "source": "dataset",
    }


if __name__ == "__main__":
    import sys
    q = sys.argv[1] if len(sys.argv) > 1 else _load()["latest"].index[0]
    out = predict_coin(q)
    out["volume_series"] = out["volume_series"][:3] + ["..."]
    print(json.dumps(out, indent=2))
