"""
Real-internet check of the LIVE lookup. Run with the API running and your key in .env:

    python scripts/check_live.py                       # bitcoin, solana, dogecoin
    python scripts/check_live.py bitcoin pepe my-coin  # any CoinGecko ids

CoinGecko ids are the last part of a coingecko.com/en/coins/<id> address.
Look at the results with your own eyes: do big healthy coins come out Healthy? Do tiny coins with
falling volume come out Declining or At risk?  (The model was trained on 2013-2018 data, so live
results are experimental.)
"""
import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://localhost:8000"
ids = sys.argv[1:] or ["bitcoin", "solana", "dogecoin"]


def post(path, body):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


for i, cid in enumerate(ids):
    t = time.time()
    s, d = post("/predict", {"coin_id": "cg:" + cid})
    print("=" * 70)
    if s != 200:
        print(f"{cid}: HTTP {s}  {d.get('detail')}")
        continue
    print(f"{d['coin']}: {d['status']}  risk {d['risk_score']}/100  prob {d['zombie_probability']}  "
          f"({time.time() - t:.1f}s, {d['history_days']} days, data to {d['data_as_of']})")
    for w in d["why"]:
        print("   -", w)
    print("   pattern:", d["death_pattern"], "| similar:", [(n['coin'], n['outcome']) for n in d["neighbors"][:3]])
