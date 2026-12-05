"""
jobs/refresh_data.py: the weekly LIVE refresh.

    python jobs/refresh_data.py                 # the 200 biggest coins on CoinGecko
    python jobs/refresh_data.py --top 50        # a smaller list (faster, fewer API calls)

What it does, in order
  1. asks CoinGecko for the N biggest coins by market cap (one call)
  2. for each coin: downloads the last 365 days of daily data and APPENDS the new days to
     data/live/daily/<coin>.csv (kept between runs, so history grows week by week)
  3. scores every coin with the current model (the same code as the live lookup)
  4. writes data/live/live_scores.csv and models_v3/live_refresh.json (shown on the Model Lab page)

It stays inside the free plan: about 2 API calls per coin, spread out at 25 per minute, and it waits
and retries when CoinGecko says "slow down". 200 coins take roughly 15 to 20 minutes.
Live data is NOT used for training (see jobs/retrain.py for why).
"""
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_ROOT), str(_ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import argparse  # noqa: E402
import json  # noqa: E402
import time  # noqa: E402
import warnings  # noqa: E402
from collections import Counter  # noqa: E402

import pandas as pd  # noqa: E402

from api.services import coingecko, predictor  # noqa: E402
from jobs.common import MODELS, ROOT, log_job, now_iso  # noqa: E402

warnings.filterwarnings("ignore")


def with_retry(fn, wait=65, tries=4, log=print):
    """Call fn(); if CoinGecko or our own limiter says 'too many calls', wait and try again."""
    for attempt in range(tries):
        try:
            return fn()
        except coingecko.LiveDataError as e:
            if e.status_code == 429 and attempt < tries - 1:
                log(f"      rate limit, waiting {wait} s ...")
                time.sleep(wait)
                continue
            raise


def append_days(path, df):
    """Merge new daily rows into the stored file (new values win for the same date)."""
    path = Path(path)
    if path.exists():
        old = pd.read_csv(path, parse_dates=["date"])
        df = pd.concat([old, df], ignore_index=True)
    df = df.drop_duplicates("date", keep="last").sort_values("date")
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False)
    return len(df)


def run(top=200, delay=2.0, data_dir=None, models_dir=None, wait=65, log=print):
    data_dir = Path(data_dir or ROOT / "data" / "live")
    models_dir = Path(models_dir or MODELS)
    coins = with_retry(lambda: coingecko.top_coins(top), wait=wait, log=log)
    log(f"got {len(coins)} coins from CoinGecko")

    rows, skipped = [], []
    for i, c in enumerate(coins, 1):
        try:
            hist = with_retry(lambda: coingecko.daily_history(c["id"]), wait=wait, log=log)
            n_days = append_days(data_dir / "daily" / f"{c['id']}.csv", hist)
            r = with_retry(lambda: predictor.predict_live(c["id"]), wait=wait, log=log)
            rows.append({"id": c["id"], "name": r["coin"], "rank": c["rank"], "status": r["status"],
                         "risk_score": r["risk_score"], "zombie_probability": r["zombie_probability"],
                         "death_pattern": r["death_pattern"] or "", "data_as_of": r["data_as_of"],
                         "days_stored": n_days, "top_reason": r["why"][0] if r["why"] else ""})
            log(f"[{i}/{len(coins)}] {r['coin']}: {r['status']} (risk {r['risk_score']})")
        except coingecko.LiveDataError as e:
            skipped.append({"id": c["id"], "reason": e.message})
            log(f"[{i}/{len(coins)}] {c['id']}: skipped, {e.message}")
        time.sleep(delay)

    data_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(data_dir / "live_scores.csv", index=False)
    counts = dict(Counter(r["status"] for r in rows))
    summary = {"refreshed_at": now_iso(), "coins_requested": len(coins), "coins_scored": len(rows),
               "coins_skipped": len(skipped), "status_counts": counts,
               "skipped_examples": skipped[:5]}
    models_dir.mkdir(parents=True, exist_ok=True)
    (models_dir / "live_refresh.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    log_job("refresh_data", len(rows) > 0, f"scored {len(rows)} of {len(coins)} coins: {counts}", models_dir=models_dir)
    return summary


def main(argv=None):
    ap = argparse.ArgumentParser(description="Refresh live data and score the biggest coins.")
    ap.add_argument("--top", type=int, default=200, help="how many coins (max 250)")
    ap.add_argument("--delay", type=float, default=2.0, help="seconds to pause between coins")
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--models-dir", default=None)
    ap.add_argument("--wait", type=int, default=65, help="seconds to wait when rate-limited")
    a = ap.parse_args(argv)
    try:
        s = run(a.top, a.delay, a.data_dir, a.models_dir, a.wait)
    except coingecko.LiveDataError as e:
        print("Refresh failed:", e.message)
        log_job("refresh_data", False, e.message, models_dir=a.models_dir)
        return 1
    print(f"\nscored {s['coins_scored']} of {s['coins_requested']} coins: {s['status_counts']}")
    return 0 if s["coins_scored"] else 1


if __name__ == "__main__":
    sys.exit(main())
