"""
features.py: ONE place where the zombie rule and every feature are calculated.

Used by notebook 05 (for the whole dataset) AND by predict_v3.py (for a single live coin from CoinGecko),
so a coin gets exactly the same numbers either way.

Put this file in  coin_check-project/src/features.py

Every feature uses only the coin's OWN price/volume history up to that month (no future data, no
market-wide totals), so it can be worked out for any coin that has about 6+ months of daily history.
"""
import numpy as np
import pandas as pd

TARGET = "became_zombie_6m"
HORIZON = 6

ORIGINAL7 = ["drawdown_from_ath", "volume_to_mcap", "volume_vs_peak",
             "volume_trend_30d", "volume_trend_90d", "volatility_30d", "coin_age_days"]
COIN_NEW = ["below2_streak", "below5_streak", "below10_streak", "months_since_peak",
            "min_ratio_3m", "min_ratio_6m", "zero_days_90", "vol_cv_6m", "mcap_trend_3m"]
FEATURES = ORIGINAL7 + COIN_NEW          # 16 features


def _streak(b):
    """length of the current run of True values ending at each row"""
    return b.groupby((~b).cumsum()).cumsum()


def build_monthly(prices):
    """prices: columns market, date, close, volume, market_cap (+ optional high).
    Returns (monthly table, first date of each coin)."""
    p = prices.copy()
    p["date"] = pd.to_datetime(p["date"])
    if "high" not in p.columns:
        p["high"] = p["close"]            # live data has no daily high: close is used instead
    p = p.sort_values(["market", "date"]).reset_index(drop=True)
    p["ret"] = p.groupby("market")["close"].pct_change().replace([np.inf, -np.inf], np.nan)
    p["month"] = p["date"].dt.to_period("M").dt.to_timestamp()
    p["zero_day"] = (p["volume"] <= 0).astype(int)
    first_date = p.groupby("market")["date"].min()
    monthly = (p.groupby(["market", "month"])
               .agg(vol=("volume", "mean"), mcap=("market_cap", "mean"),
                    close_last=("close", "last"), high_max=("high", "max"),
                    ret_std=("ret", "std"), days_obs=("date", "count"),
                    zero_days=("zero_day", "sum"))
               .reset_index())
    return monthly, first_date


def build_panel(monthly, global_last, threshold=0.01, n_months=3):
    """One row per coin per month up to global_last. Months with no data count as volume 0.
    A coin is a zombie when volume <= threshold x its own running peak for n_months in a row."""
    parts = []
    for coin, g in monthly.groupby("market"):
        g = g.set_index("month")
        g = g.reindex(pd.date_range(g.index.min(), global_last, freq="MS"))
        g["market"] = coin
        g["observed"] = g["days_obs"].notna()
        g["vol_f"] = g["vol"].fillna(0.0)
        g["peak"] = g["vol_f"].cummax()
        below = (g["peak"] > 0) & (g["vol_f"] <= threshold * g["peak"])
        g["in_zombie"] = (below.astype(int).rolling(n_months, min_periods=n_months).min()
                          .fillna(0).astype(bool))
        parts.append(g)
    return pd.concat(parts).rename_axis("month").reset_index()


def add_features(panel, first_date, horizon=HORIZON, with_target=True):
    p = panel.sort_values(["market", "month"]).reset_index(drop=True).copy()

    # ---- original 7 ----
    p["ath"] = p.groupby("market")["high_max"].cummax()
    p["ath"] = p.groupby("market")["ath"].ffill()
    p["drawdown_from_ath"] = (1 - p["close_last"] / p["ath"]).clip(0, 1)
    p["volume_vs_peak"] = np.where(p["peak"] > 0, p["vol_f"] / p["peak"], np.nan)
    p["mcap_f"] = p.groupby("market")["mcap"].transform(lambda s: s.where(s > 0).ffill())
    p["volume_to_mcap"] = np.log1p(p["vol_f"] / p["mcap_f"])
    p["_lv"] = np.log1p(p["vol_f"])
    p["volume_trend_30d"] = p.groupby("market")["_lv"].diff(1)
    p["_lv3"] = p.groupby("market")["_lv"].transform(lambda s: s.rolling(3, min_periods=3).mean())
    p["volume_trend_90d"] = p.groupby("market")["_lv3"].diff(3)
    p["volatility_30d"] = np.log1p(p["ret_std"])
    p["coin_age_days"] = (p["month"] + pd.offsets.MonthEnd(0) - p["market"].map(first_date)).dt.days

    # ---- how close is the coin to the zombie rule? ----
    for pct in (2, 5, 10):
        p[f"_b{pct}"] = (p["peak"] > 0) & (p["vol_f"] <= pct / 100 * p["peak"])
        p[f"below{pct}_streak"] = p.groupby("market")[f"_b{pct}"].transform(_streak).astype(float)

    p["_cnt"] = p.groupby("market").cumcount()
    p["_pk"] = np.where((p["vol_f"] >= p["peak"]) & (p["vol_f"] > 0), p["_cnt"], np.nan)
    p["_pk"] = p.groupby("market")["_pk"].ffill()
    p["months_since_peak"] = p["_cnt"] - p["_pk"]

    p["min_ratio_3m"] = p.groupby("market")["volume_vs_peak"].transform(lambda s: s.rolling(3, min_periods=3).min())
    p["min_ratio_6m"] = p.groupby("market")["volume_vs_peak"].transform(lambda s: s.rolling(6, min_periods=3).min())

    p["_zd"] = p["zero_days"].fillna(30)
    p["zero_days_90"] = p.groupby("market")["_zd"].transform(lambda s: s.rolling(3, min_periods=3).sum())

    roll = p.groupby("market")["vol_f"]
    mean6 = roll.transform(lambda s: s.rolling(6, min_periods=4).mean())
    std6 = roll.transform(lambda s: s.rolling(6, min_periods=4).std())
    p["vol_cv_6m"] = np.where(mean6 > 0, std6 / mean6, 0.0)
    p.loc[mean6.isna() | std6.isna(), "vol_cv_6m"] = np.nan

    p["_lm"] = np.log(p["mcap_f"].where(p["mcap_f"] > 0))
    p["mcap_trend_3m"] = p.groupby("market")["_lm"].diff(3)

    if with_target:
        p["_z"] = p["in_zombie"].astype(float)
        p[TARGET] = p.groupby("market")["_z"].transform(
            lambda s: s[::-1].rolling(horizon, min_periods=horizon).max()[::-1].shift(-1))
    return p


def make_snapshots(p, min_age_days=180):
    """Training rows: observed month, not already a zombie, outcome visible, coin at least 180 days old."""
    mask = (p["observed"] & ~p["in_zombie"] & p[TARGET].notna() & (p["coin_age_days"] >= min_age_days))
    snap = p.loc[mask, ["market", "month"] + FEATURES + [TARGET]].replace([np.inf, -np.inf], np.nan).dropna()
    snap[TARGET] = snap[TARGET].astype(int)
    return snap.reset_index(drop=True)


def latest_rows(p):
    """Most recent observed month of every coin (used by the app for coins in the dataset)."""
    obs = p[p["observed"]].replace([np.inf, -np.inf], np.nan).dropna(subset=FEATURES)
    latest = obs.groupby("market").tail(1)[["market", "month", "in_zombie"] + FEATURES].copy()
    latest = latest.rename(columns={"in_zombie": "zombie_now"})
    latest["data_as_of"] = (latest["month"] + pd.offsets.MonthEnd(0)).dt.strftime("%Y-%m-%d")
    return latest.reset_index(drop=True)


def live_features(df, name="live coin", min_age_days=180, known_first_date=None):
    """Features for ONE coin that is not in the dataset.

    df: daily rows with columns  date, close, volume, market_cap   (optional: high)
    known_first_date: optional real start date of the coin (e.g. CoinGecko's genesis date). The free API only
    returns 1 year of history, so without it every live coin would look at most one year old.
    Returns dict(features, zombie_now, data_as_of, monthly) or raises ValueError with a readable reason.
    """
    d = df.copy()
    d["market"] = name
    d = d.dropna(subset=["date", "close", "volume"])
    d = d[(d["close"] > 0) & (d["volume"] >= 0)]
    if "market_cap" not in d.columns:
        d["market_cap"] = np.nan
    if len(d) == 0:
        raise ValueError("no usable daily rows (need date, close, volume)")
    monthly, first_date = build_monthly(d)
    if known_first_date is not None:
        k = pd.Timestamp(known_first_date)
        if k < first_date.iloc[0]:
            first_date = pd.Series({name: k})
    last = monthly["month"].max()
    panel = build_panel(monthly, last)
    p = add_features(panel, first_date, with_target=False).replace([np.inf, -np.inf], np.nan)
    row = p[p["observed"]].iloc[-1]
    if row[FEATURES].isna().any():
        raise ValueError("not enough history to calculate every feature (about 7 months of daily data are needed)")
    if row["coin_age_days"] < min_age_days:
        raise ValueError(f"coin is too young: {int(row['coin_age_days'])} days of history, need {min_age_days}")
    return {"features": {k: float(row[k]) for k in FEATURES},
            "zombie_now": bool(row["in_zombie"]),
            "data_as_of": str((row["month"] + pd.offsets.MonthEnd(0)).date()),
            "monthly": monthly[["month", "vol"]]}
