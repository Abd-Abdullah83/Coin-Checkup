# Coin Checkup

An early-warning system for dead crypto coins. It learns what dying coins looked like in 2013 to 2018 and warns beginners
before they get stuck holding a coin they cannot sell. Activity patterns only. Not investment advice.

## Quick start (Windows PowerShell, from the project root)

    py -m venv .venv
    .\.venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    python scripts\doctor.py              # checks your setup
    uvicorn api.main:app --reload

Open http://localhost:8000/ (test page with "Check a coin", "Model Lab" and "Crypto Coroner" tabs) and
http://localhost:8000/docs (API docs).

## Data (not in the repo)

The raw data is the public dataset by Gandal, Hamrick, Moore and Vasek (2021), doi:10.7910/DVN/JPEF8T.
Put the downloaded files in `data/raw/` (see `data/raw/README.txt`) and run notebooks 01 and 02 to create `data/processed/`.
Only the trained models (`models_v3/`) are needed to run the API; the data is only needed to retrain.

## Live lookup (coins not in the dataset)

1. Create a free CoinGecko Demo API key in the CoinGecko developer dashboard.
2. Copy `.env.example` to a new file named `.env` and paste the key after `COINGECKO_API_KEY=`.
3. Restart uvicorn. The page header should say "live lookup: key set".
4. In the search box, type a name and click "Search live coins on CoinGecko".

Live results are always marked EXPERIMENTAL. Check them with `python scripts\check_live.py bitcoin solana`.

## Weekly jobs (refresh + retrain)

    python jobs/refresh_data.py --top 50      # score the biggest live coins (about 5 minutes for 50)
    python jobs/retrain.py                    # rebuild models into models_v3_candidate/ (about 30 seconds)
    python jobs/retrain.py --promote          # ...and replace models_v3/ if the safety checks pass
    python jobs/compress_data.py              # once: makes data/processed/prices_clean.csv.gz for GitHub

`.github/workflows/retrain.yml` runs both every Monday (and on demand from the Actions tab).
Retraining on the same labelled data gives the same model; live data is scored, not trained on.
After a promote, restart uvicorn (or call POST /admin/reload with your ADMIN_TOKEN).

## API

    GET  /health                       API and model status
    GET  /coins?query=doge             search coins in the dataset
    GET  /coins?query=sol&live=true    search CoinGecko (ids look like cg:solana)
    POST /chat {"message","coin_id"}   rule-based Crypto Coroner chatbot
    POST /predict {"coin_id": "..."}   (cg:<id> = live)  verdict, risk score, why, similar coins, volume, galaxy position
    GET  /galaxy                       position and status of every coin
    GET  /model-lab                    metrics, last trained, live refresh and job log
    POST /admin/reload                 re-read model files (needs ADMIN_TOKEN)
    GET  /model-lab/chart/{name}       rolling_comparison | feature_importance (PNG)

## Tests

    pip install -r requirements-dev.txt
    python -m pytest -q                 # about 1 minute
    python scripts\check_api.py         # with the API running in another terminal

## Deploy

Free hosting on Render using the included `Dockerfile` and `render.yaml`:
1. Push the repository to GitHub (`models_v3/` must be committed; `data/` and `.env` must not).
2. Render dashboard: New + Blueprint, choose the repo.
3. Type your `COINGECKO_API_KEY` in the Render dashboard (environment). Set `ALLOWED_ORIGINS` if the frontend is hosted elsewhere.
4. Open `https://<your-service>.onrender.com/health`. The free plan sleeps after about 15 minutes; wake it before a demo.

Other settings (all optional): `ADMIN_TOKEN`, `LIVE_LIMIT_PER_MIN_PER_IP` (default 10), `CHAT_LIMIT_PER_MIN_PER_IP` (default 30),
`COINGECKO_MAX_CALLS_PER_MIN` (default 25).

## Layout

    api/        FastAPI app (main.py), services: predictor, chat, coingecko, ratelimit
    web/        lite test page (plain HTML, CSS and JavaScript)
    src/        features.py, predict_v3.py (the model code)
    models_v3/  saved models and the files the API reads
    jobs/       refresh_data.py, retrain.py, compress_data.py
    notebooks/  01_cleaning, 02_labels_features, 03_models, v3 (final model), v4 (XGBoost test)
    tests/      pytest tests
    scripts/    doctor.py, check_api.py, check_live.py
    docs/       DEMO_SCRIPT.md, BACKEND_STATUS.md (PRD coverage and limitations)
    .github/    workflows/retrain.yml (weekly job)
