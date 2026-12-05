"""
Coin Checkup API (Phase 6, final).

Run from the project root:
    uvicorn api.main:app --reload
Then open  http://localhost:8000/       (lite test page)
      and  http://localhost:8000/docs   (interactive API docs)
"""
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from api.services import chat, coingecko, predictor
from api.services.ratelimit import Limiter, client_ip

WEB = Path(__file__).resolve().parents[1] / "web"


def _env_int(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


# Per-visitor limits (calls per minute). Live lookups cost CoinGecko quota, so they are the strictest.
live_limiter = Limiter(_env_int("LIVE_LIMIT_PER_MIN_PER_IP", 10), 60)
chat_limiter = Limiter(_env_int("CHAT_LIMIT_PER_MIN_PER_IP", 30), 60)


def _guard(limiter, request: Request):
    peer = request.client.host if request.client else None
    wait = limiter.check(client_ip(request.headers.get("x-forwarded-for"), peer))
    if wait:
        raise HTTPException(status_code=429, detail=f"Too many requests. Please try again in {wait} seconds.",
                            headers={"Retry-After": str(wait)})


@asynccontextmanager
async def lifespan(app):
    predictor.load()          # load the models once, so the first request is fast
    yield


app = FastAPI(title="Coin Checkup API", version="1.0.0", lifespan=lifespan)

# CORS: which other websites may call this API from a browser. Default "*" (anyone).
# For the deployed site set ALLOWED_ORIGINS=https://your-frontend.example.com (comma-separated for several).
_origins = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()] or ["*"]
app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["*"], allow_headers=["*"])


class PredictRequest(BaseModel):
    coin_id: str = Field(min_length=1, max_length=100, examples=["Bitcoin (BTC)"])


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=500)
    coin_id: Optional[str] = Field(default=None, max_length=100)


@app.get("/health")
def health():
    return {**predictor.info(), "live_lookup": coingecko.status()}


@app.get("/coins")
def coins(request: Request, query: str = Query("", max_length=60), limit: int = Query(10, ge=1, le=50),
          live: bool = False):
    """live=false: coins in our dataset.  live=true: search CoinGecko instead (uses the free-plan quota)."""
    if not live:
        return predictor.search(query, limit)
    _guard(live_limiter, request)
    try:
        return predictor.search_live(query, limit)
    except coingecko.LiveDataError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


@app.post("/predict")
def predict(req: PredictRequest, request: Request):
    if req.coin_id.strip().lower().startswith(coingecko.PREFIX):
        _guard(live_limiter, request)
    try:
        return predictor.predict(req.coin_id)
    except predictor.CoinNotFound:
        raise HTTPException(status_code=404, detail=f"Coin not found in the dataset: {req.coin_id}. "
                                                    "Try the live search for newer coins.")
    except coingecko.LiveDataError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@app.get("/galaxy")
def galaxy():
    return predictor.galaxy()


@app.post("/chat")
def chat_endpoint(req: ChatRequest, request: Request):
    _guard(chat_limiter, request)
    return chat.reply(req.message, req.coin_id, predict_fn=predictor.predict, model_lab_fn=predictor.model_lab)


@app.post("/admin/reload")
def admin_reload(x_admin_token: Optional[str] = Header(default=None)):
    """Re-read the model files after a retrain. Disabled unless ADMIN_TOKEN is set in .env / the environment."""
    token = os.environ.get("ADMIN_TOKEN", "")
    if not token:
        raise HTTPException(status_code=403, detail="Reload is disabled (no ADMIN_TOKEN is set).")
    if not secrets.compare_digest((x_admin_token or "").encode(), token.encode()):
        raise HTTPException(status_code=403, detail="Wrong admin token.")
    return predictor.reload()


@app.get("/model-lab")
def model_lab():
    return predictor.model_lab()


@app.get("/model-lab/chart/{name}")
def model_lab_chart(name: str):
    path = predictor.chart_path(name)
    if path is None:
        raise HTTPException(status_code=404, detail="Unknown chart")
    return FileResponse(path, media_type="image/png")


# The lite test page. Mounted last so it never hides the API routes above.
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
