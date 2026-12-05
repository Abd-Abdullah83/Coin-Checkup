"""
Checks that your folder is set up correctly after installing the phase zips.
Run from the project root (with your virtual environment active):

    python scripts/doctor.py

PASS = fine, WARN = works but look at it, FAIL = must fix.
"""
import importlib.metadata as md
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
fails = 0


def show(level, text):
    global fails
    fails += level == "FAIL"
    print(f"{level:5} {text}")


# 1. libraries ---------------------------------------------------------------------------------
print(f"Python {sys.version.split()[0]}")
for pkg, want in (("numpy", "2.4.6"), ("pandas", "3.0.3"), ("scikit-learn", "1.9.0"), ("joblib", "1.5.3")):
    try:
        have = md.version(pkg)
        show("PASS" if have == want else "WARN", f"{pkg} {have}" + ("" if have == want else f" (models were saved with {want})"))
    except md.PackageNotFoundError:
        show("FAIL", f"{pkg} is not installed (pip install -r requirements.txt)")
for pkg in ("fastapi", "uvicorn"):
    try:
        show("PASS", f"{pkg} {md.version(pkg)}")
    except md.PackageNotFoundError:
        show("FAIL", f"{pkg} is not installed (pip install -r requirements.txt)")
for pkg, why in (("pytest", "to run the tests"), ("httpx", "for tests/test_api.py"), ("matplotlib", "to refresh the two chart images")):
    try:
        md.version(pkg)
        show("PASS", f"{pkg} installed")
    except md.PackageNotFoundError:
        show("WARN", f"{pkg} not installed ({why}: pip install -r requirements-dev.txt / requirements-jobs.txt)")

# 2. files -------------------------------------------------------------------------------------
REQUIRED = {
    "model code": ["src/features.py", "src/predict_v3.py"],
    "models": ["models_v3/" + f for f in ("risk_models.pkl", "calibrator.pkl", "scaler_v3.pkl", "knn_v3.pkl", "kmeans_v3.pkl",
                                          "pca_v3.pkl", "score_reference.npy", "config_v3.json", "metrics_v3.json",
                                          "neighbor_pool_v3.csv", "galaxy_v3.csv", "coin_latest_v3.csv",
                                          "volume_monthly.csv", "rolling_comparison.png", "feature_importance_v3.png")],
    "phase 1 (core API)": ["api/main.py", "api/services/predictor.py", "web/index.html", "web/js/app.js", "web/css/style.css"],
    "phase 2 (model lab)": ["tests/test_predictor.py", "scripts/check_api.py"],
    "phase 3 (chatbot)": ["api/services/chat.py", "tests/test_chat.py"],
    "phase 4 (live lookup)": ["api/services/coingecko.py", "tests/test_live.py", "scripts/check_live.py", ".env.example"],
    "phase 5 (jobs)": ["jobs/retrain.py", "jobs/refresh_data.py", "jobs/common.py", ".github/workflows/retrain.yml"],
    "phase 6 (delivery)": ["api/services/ratelimit.py", "tests/test_api.py", "Dockerfile", "render.yaml", "docs/DEMO_SCRIPT.md"],
}
for group, files in REQUIRED.items():
    missing = [f for f in files if not Path(f).exists()]
    show("FAIL" if missing else "PASS", f"{group}: " + ("all files present" if not missing else "missing " + ", ".join(missing)))

# 3. the model really works --------------------------------------------------------------------
try:
    from api.services import predictor
    r = predictor.predict("Bitcoin (BTC)")
    ok = r["status"] == "Healthy" and r["risk_score"] == 29 and len(r["neighbors"]) == 5
    show("PASS" if ok else "FAIL", f"model check: Bitcoin is {r['status']}, risk {r['risk_score']}, {len(r['neighbors'])} similar coins"
                                    + ("" if ok else " (expected Healthy, 29, 5)"))
    counts = predictor.info()["status_counts"]
    show("PASS" if counts == {"Healthy": 604, "At risk": 96, "Declining": 37} else "WARN", f"status counts {counts}")
except Exception as e:  # noqa: BLE001
    show("FAIL", f"model could not run: {type(e).__name__}: {e}")

# 4. configuration and data (warnings only) -----------------------------------------------------
try:
    from api.services import coingecko
    show("PASS" if coingecko.api_key() else "WARN", "COINGECKO_API_KEY is set" if coingecko.api_key()
         else "no COINGECKO_API_KEY: live lookup works but with stricter limits (copy .env.example to .env)")
except Exception:  # noqa: BLE001
    pass
for f, why in (("data/processed/prices_clean.csv", "needed to retrain"), ("data/processed/prices_clean.csv.gz", "needed for the GitHub workflow")):
    show("PASS" if Path(f).exists() else "WARN", f"{f} " + ("found" if Path(f).exists() else f"not found ({why})"))
log = ROOT / "models_v3" / "job_log.json"
if log.exists():
    last = json.loads(log.read_text())[-1]
    show("PASS", f"last job: {last['job']} at {last['finished_at'][:16]} ({'ok' if last['ok'] else 'FAILED'})")
else:
    show("WARN", "no job has run yet (python jobs/retrain.py, python jobs/refresh_data.py --top 20)")

# 5. is the API running? -----------------------------------------------------------------------
try:
    with urllib.request.urlopen("http://localhost:8000/health", timeout=3) as resp:
        d = json.loads(resp.read())
        show("PASS", f"API is running on port 8000 ({d['coins_in_dataset']} coins, live key set: {d['live_lookup']['api_key_set']})")
except Exception:  # noqa: BLE001
    show("WARN", "API is not running on port 8000 (start it: uvicorn api.main:app --reload)")

print("\nEverything required is in place." if not fails else f"\n{fails} problem(s) to fix (see FAIL lines).")
sys.exit(1 if fails else 0)
