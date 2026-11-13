"""Gets predictions from the model.

Two ways (chosen automatically):
  1. MODEL_URL is set  -> ask the model server running in Google Colab (development)
  2. MODEL_URL is empty and backend/model/voltlens_bundle.joblib exists -> run the model inside this backend (hosting)
"""
import os

import httpx
from fastapi import HTTPException

import model_local

# MODEL_URL can be changed while the backend is running (see PUT /api/model-url).
STATE = {"url": os.getenv("MODEL_URL", "").rstrip("/")}
KEY = os.getenv("MODEL_API_KEY", "change-me")
HEADERS = {"x-api-key": KEY, "ngrok-skip-browser-warning": "1"}
NOT_RUNNING = ("The model is not running. Start the Colab server and set MODEL_URL, "
               "or put voltlens_bundle.joblib in backend/model/.")


def mode() -> str:
    if STATE["url"]:
        return "colab"
    return "local" if model_local.available() else "none"


def predict(payload: dict) -> dict:
    if mode() == "local":
        try:
            return model_local.predict(payload)
        except ValueError as e:
            raise HTTPException(422, str(e))
    if mode() == "none":
        raise HTTPException(503, NOT_RUNNING)
    try:
        r = httpx.post(f"{STATE['url']}/predict", json=payload, headers=HEADERS, timeout=60)
    except httpx.HTTPError:
        raise HTTPException(503, NOT_RUNNING)
    if r.status_code == 200:
        return r.json()
    if r.status_code in (401, 422):
        raise HTTPException(r.status_code, r.json().get("detail", "Model rejected the request"))
    raise HTTPException(503, NOT_RUNNING)


def health() -> dict:
    """Is a model available?"""
    m = mode()
    if m == "local":
        try:
            b = model_local.bundle()
            return {"reachable": True, "mode": "local", "detail": {"version": b["version"], "trained_at": b.get("trained_at")}}
        except Exception as e:
            return {"reachable": False, "mode": "local", "detail": "could not load the model file: " + str(e)[:150]}
    if m == "none":
        return {"reachable": False, "mode": "none", "detail": "no MODEL_URL and no model file"}
    try:
        r = httpx.get(f"{STATE['url']}/health", headers=HEADERS, timeout=8)
        return {"reachable": r.status_code == 200, "mode": "colab", "detail": r.json() if r.status_code == 200 else r.text[:100]}
    except Exception:
        return {"reachable": False, "mode": "colab", "detail": "no answer from the model server"}
