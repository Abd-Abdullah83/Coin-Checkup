"""
Checks a RUNNING API against the PRD contract.   Start the API first, then:

    python scripts/check_api.py                      (default http://localhost:8000)
    python scripts/check_api.py http://localhost:8000

Uses only the Python standard library.
"""
import json
import sys
import urllib.error
import urllib.request

BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
fails = 0


def call(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")


def check(name, ok, extra=""):
    global fails
    print(("PASS  " if ok else "FAIL  ") + name + (f"  ({extra})" if extra else ""))
    fails += 0 if ok else 1


s, h = call("/health")
check("GET /health", s == 200 and h.get("coins_in_dataset") == 737, f"coins={h.get('coins_in_dataset')}")

s, c = call("/coins?query=doge")
check("GET /coins?query=doge", s == 200 and any(x["id"] == "Dogecoin (DOGE)" for x in c), f"{len(c)} hits")

s, c = call("/coins?query=")
check("GET /coins empty query returns []", s == 200 and c == [])

KEYS = {"coin", "status", "risk_score", "zombie_probability", "why", "death_pattern",
        "neighbors", "volume_series", "galaxy_xyz", "data_as_of", "source"}
for coin, want in [("Bitcoin (BTC)", "Healthy"), ("BriaCoin (BRIA)", "At risk"), ("GameUnits (UNITS)", "Declining")]:
    s, p = call("/predict", {"coin_id": coin})
    ok = s == 200 and KEYS <= set(p) and p["status"] == want and 0 <= p["risk_score"] <= 100 \
        and len(p["neighbors"]) == 5 and len(p["galaxy_xyz"]) == 3 and p["source"] == "dataset"
    check(f"POST /predict {coin}", ok, f"{p.get('status')} / risk {p.get('risk_score')}")

s, p = call("/predict", {"coin_id": "Not A Real Coin 123"})
check("POST /predict unknown coin gives 404", s == 404, p.get("detail", ""))

s, g = call("/galaxy")
check("GET /galaxy", s == 200 and len(g) == 737 and len(g[0]["xyz"]) == 3, f"{len(g)} points")

s, ml = call("/model-lab")
cm = ml.get("confusion_matrix", [[0, 0], [0, 0]])
check("GET /model-lab", s == 200 and sum(map(sum, cm)) == 1000 and 0 < ml.get("precision", 0) < 1
      and ml.get("last_trained") and len(ml.get("models_2017", [])) == 6, f"matrix={cm}")
try:
    with urllib.request.urlopen(BASE + "/model-lab/chart/rolling_comparison", timeout=30) as r:
        check("GET /model-lab/chart/rolling_comparison is a PNG", r.headers.get("content-type") == "image/png")
except urllib.error.HTTPError as e:
    check("GET /model-lab/chart/rolling_comparison is a PNG", False, str(e.code))
try:
    urllib.request.urlopen(BASE + "/model-lab/chart/risk_models.pkl", timeout=30)
    check("chart route refuses other files", False)
except urllib.error.HTTPError as e:
    check("chart route refuses other files", e.code == 404)

s, ch = call("/chat", {"message": "why is it risky?", "coin_id": "BriaCoin (BRIA)"})
check("POST /chat explains a verdict", s == 200 and "At risk" in ch.get("reply", "") and ch.get("suggestions"))
s, ch = call("/chat", {"message": "is it safe to buy?", "coin_id": "BriaCoin (BRIA)"})
check("POST /chat refuses investment advice", s == 200 and "can't tell you whether to buy" in ch.get("reply", ""))
s, ch = call("/chat", {"message": "what is liquidity?"})
check("POST /chat answers a glossary question without a coin", s == 200 and "sell" in ch.get("reply", ""))
s, ch = call("/chat", {"message": ""})
check("POST /chat rejects an empty message (422)", s == 422)

check("/health reports live lookup status", "live_lookup" in h and "api_key_set" in h["live_lookup"],
      f"key set: {h.get('live_lookup', {}).get('api_key_set')}")
s, r = call("/predict", {"coin_id": "cg:../etc/passwd"})
check("POST /predict rejects a bad live id without any request", s in (404, 422), r.get("detail", ""))
s, r = call("/predict", {"coin_id": "solana"})
check("POST /predict plain unknown id suggests live search", s == 404 and "live" in r.get("detail", "").lower())

print("\nALL PASSED" if fails == 0 else f"\n{fails} CHECK(S) FAILED")
sys.exit(1 if fails else 0)
