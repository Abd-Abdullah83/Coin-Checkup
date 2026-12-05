"""
predict_v2.py: same job and same output shape as predict.py, but uses the improved model from notebook 04.

Put this file in  coin_check-project/src/predict_v2.py
It reads from      coin_check-project/models_v2/        (written by notebook 04)
                   coin_check-project/models/           (notebook 03: only for neighbours + death pattern)
                   coin_check-project/data/processed/   (coin_latest_features_v2.csv from notebook 04,
                                                         monthly_volume.csv from notebook 02)

Usage from the backend (identical to predict.py):
    from src.predict_v2 import predict_coin, search_coins
"""
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "models"
MODELS2 = ROOT / "models_v2"
PROCESSED = ROOT / "data" / "processed"

_cache = {}


def _load():
    if _cache:
        return _cache
    cfg1 = json.load(open(MODELS / "model_config.json"))
    cfg2 = json.load(open(MODELS2 / "model_config_v2.json"))
    _cache.update(
        cfg1=cfg1, cfg2=cfg2,
        # new risk model
        risk=joblib.load(MODELS2 / "risk_model.pkl"),
        scaler2=joblib.load(MODELS2 / "scaler_v2.pkl"),
        lo2=pd.Series(cfg2["clip_low"]), hi2=pd.Series(cfg2["clip_high"]),
        ref=np.load(MODELS2 / "score_reference.npy"),
        # old artefacts, reused for neighbours and death pattern (original 7 features)
        scaler1=joblib.load(MODELS / "scaler.pkl"),
        knn=joblib.load(MODELS / "knn.pkl"),
        kmeans=joblib.load(MODELS / "kmeans.pkl"),
        lo1=pd.Series(cfg1["clip_low"]), hi1=pd.Series(cfg1["clip_high"]),
        pool=pd.read_csv(MODELS / "neighbor_pool.csv", parse_dates=["month"]),
        galaxy=pd.read_csv(MODELS2 / "galaxy_v2.csv").set_index("coin"),
        latest=pd.read_csv(PROCESSED / "coin_latest_features_v2.csv").set_index("market"),
        monthly=pd.read_csv(PROCESSED / "monthly_volume.csv", parse_dates=["month"]),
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
    if f.get("share_change_3m", 0) < -0.5:
        reasons.append("The coin is losing its share of total market trading")
    if f["coin_age_days"] < 365:
        reasons.append("The coin is young (less than a year of history)")
    return reasons


def predict_coin(coin_id):
    c = _load()
    cfg1, cfg2 = c["cfg1"], c["cfg2"]
    name = _find(coin_id)
    row = c["latest"].loc[name]
    zombie_now = bool(row["zombie_now"])
    f = {k: float(row[k]) for k in cfg2["features"]}

    # new risk model
    X2 = pd.DataFrame([f])[cfg2["features"]].clip(c["lo2"], c["hi2"], axis=1)
    p = float(c["risk"].predict_proba(c["scaler2"].transform(X2))[0, 1])

    if zombie_now or p >= cfg2["at_risk_threshold"]:
        status = "At risk"
    elif p >= cfg2["declining_threshold"]:
        status = "Declining"
    else:
        status = "Healthy"
    risk_score = int(round(np.searchsorted(c["ref"], p, side="right") / len(c["ref"]) * 100))

    # old 7-feature space, for neighbours and death pattern
    f7 = {k: f[k] for k in cfg1["features"]}
    X1 = pd.DataFrame([f7])[cfg1["features"]].clip(c["lo1"], c["hi1"], axis=1)
    Xs1 = c["scaler1"].transform(X1)

    pattern = None
    if status != "Healthy":
        pattern = cfg1["cluster_names"][str(int(c["kmeans"].predict(Xs1)[0]))]

    dist, idx = c["knn"].kneighbors(Xs1, n_neighbors=5)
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
        "risk_score": risk_score,                      # 0-100: riskier than this % of current coins
        "zombie_probability": round(p, 3),             # model estimate, approximate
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
