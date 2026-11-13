"""VoltLens backend (FastAPI).

Browser (website)  ->  this backend  ->  MongoDB      (users + saved analyses)
                                     ->  Colab model   (predictions)

Run:  uvicorn main:app --reload --port 8000
Docs: http://localhost:8000/docs
"""
import os
from datetime import datetime, timezone
from typing import List, Optional

from dotenv import load_dotenv

load_dotenv()  # read the .env file BEFORE the other modules read their settings

from fastapi import Depends, FastAPI, Header, HTTPException  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from pydantic import BaseModel, EmailStr, Field  # noqa: E402
from pymongo.errors import DuplicateKeyError  # noqa: E402

import auth  # noqa: E402
import db  # noqa: E402
import model_client  # noqa: E402

app = FastAPI(title="VoltLens API", version="1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("FRONTEND_ORIGIN", "http://localhost:5500").split(",")],  # comma-separated
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- request shapes (Pydantic checks them automatically) ----------
class SignUp(BaseModel):
    name: str = Field(min_length=2, max_length=40)
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)


class Login(BaseModel):
    email: EmailStr
    password: str


class GoogleIn(BaseModel):
    credential: str


class Car(BaseModel):
    name: str = "My EV"
    rated_range_km: float = Field(gt=50, le=1000)
    battery_kwh: Optional[float] = None
    cycles: int = Field(ge=0, le=5000)


class Reading(BaseModel):
    soc_percent: Optional[float] = Field(None, ge=0, le=100)
    temp_c: float = Field(ge=-40, le=100)
    voltage_v: Optional[float] = None
    current_a: Optional[float] = None


class PredictIn(BaseModel):
    car: Car
    reading: Reading
    readings: List[dict] = []  # rows of an uploaded drive log (optional)


class AnalysisIn(BaseModel):
    id: str = Field(min_length=3, max_length=40)
    car: str = Field(max_length=60)
    at: int
    R: float
    soc: float
    T: float
    c: int
    soh: float
    rul: int
    range: float
    kwh: float = 0
    anomalies: int = 0


def token_reply(user: dict) -> dict:
    return {"token": auth.make_token(str(user["_id"])), "user": auth.public_user(user)}


# ---------- health ----------
@app.get("/api/health")
def health():
    return {"backend": "ok", "database": db.ping(), "database_mode": "memory" if db.USING_MEMORY else "mongodb",
            "model": model_client.health()}


# ---------- accounts ----------
@app.post("/api/auth/signup")
def signup(body: SignUp):
    doc = {
        "name": body.name.strip(),
        "email": body.email.lower(),
        "password_hash": auth.hash_password(body.password),
        "color": auth.random_color(),
        "created_at": datetime.now(timezone.utc),
    }
    try:
        doc["_id"] = db.users.insert_one(doc).inserted_id
    except DuplicateKeyError:
        raise HTTPException(409, "An account with this email already exists")
    return token_reply(doc)


@app.post("/api/auth/login")
def login(body: Login):
    user = db.users.find_one({"email": body.email.lower()})
    if not user or not auth.check_password(body.password, user.get("password_hash", "")):
        raise HTTPException(401, "Email or password is incorrect")
    return token_reply(user)


@app.post("/api/auth/google")
def google_login(body: GoogleIn):
    """Sign in / sign up with Google. The website sends the Google ID token."""
    client_id = os.getenv("GOOGLE_CLIENT_ID", "")
    if not client_id:
        raise HTTPException(503, "Google sign-in is not set up (GOOGLE_CLIENT_ID is empty)")
    from google.auth.transport import requests as grequests
    from google.oauth2 import id_token

    try:
        info = id_token.verify_oauth2_token(body.credential, grequests.Request(), client_id)
    except ValueError:
        raise HTTPException(401, "Google sign-in failed")
    email = info["email"].lower()
    user = db.users.find_one({"email": email})
    if not user:
        user = {"name": info.get("name") or email.split("@")[0], "email": email, "password_hash": "",
                "color": auth.random_color(), "created_at": datetime.now(timezone.utc)}
        user["_id"] = db.users.insert_one(user).inserted_id
    return token_reply(user)


@app.get("/api/auth/me")
def me(user: dict = Depends(auth.current_user)):
    return auth.public_user(user)


# ---------- prediction (needs the Colab model to be running) ----------
@app.post("/api/predict")
def predict(body: PredictIn):
    r, car = body.reading, body.car
    if r.soc_percent is None and r.voltage_v is None:
        raise HTTPException(422, "Send soc_percent or voltage_v")
    payload = {
        "rated_range_km": car.rated_range_km,
        "cycles": car.cycles,
        "temp_c": r.temp_c,
        "soc_percent": r.soc_percent,
        "voltage_v": r.voltage_v,
        "current_a": r.current_a,
        "battery_kwh": car.battery_kwh,
        "readings": body.readings[:3000],
    }
    return model_client.predict(payload)


# ---------- saved analyses (one document per analysis, linked to the user) ----------
@app.post("/api/analyses")
def save_analysis(body: AnalysisIn, user: dict = Depends(auth.current_user)):
    doc = body.model_dump()
    doc["_id"] = doc.pop("id")
    doc["user_id"] = str(user["_id"])
    try:
        db.analyses.insert_one(doc)
    except DuplicateKeyError:
        raise HTTPException(409, "This analysis id already exists")
    return {"id": doc["_id"]}


@app.get("/api/analyses")
def list_analyses(user: dict = Depends(auth.current_user)):
    rows = db.analyses.find({"user_id": str(user["_id"])}).sort("at", -1).limit(500)
    return [{"id": r["_id"], **{k: v for k, v in r.items() if k not in ("_id", "user_id")}} for r in rows]


@app.delete("/api/analyses/{analysis_id}")
def delete_analysis(analysis_id: str, user: dict = Depends(auth.current_user)):
    res = db.analyses.delete_one({"_id": analysis_id, "user_id": str(user["_id"])})
    if not res.deleted_count:
        raise HTTPException(404, "Analysis not found")
    return {"deleted": analysis_id}


# ---------- change the Colab address without restarting ----------
class ModelUrl(BaseModel):
    url: str


@app.put("/api/model-url")
def set_model_url(body: ModelUrl, x_admin_key: str = Header(None)):
    if x_admin_key != os.getenv("ADMIN_KEY", "change-me-too"):
        raise HTTPException(401, "Wrong admin key")
    model_client.STATE["url"] = body.url.rstrip("/")
    return {"model_url": model_client.STATE["url"]}

from pathlib import Path
from fastapi.staticfiles import StaticFiles

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="site")