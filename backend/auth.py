"""Passwords (bcrypt) and login tokens (JWT)."""
import os
import random
import time

import bcrypt
import jwt
from bson import ObjectId
from fastapi import Header, HTTPException

import db

SECRET = os.getenv("JWT_SECRET", "dev-secret-change-me")
ALGORITHM = "HS256"
TOKEN_DAYS = 7

# Avatar colours (like Microsoft Teams). One is picked when the account is created.
COLORS = ["#6264A7", "#C4314B", "#0F7B6C", "#CA5010", "#8764B8",
          "#038387", "#B146C2", "#498205", "#986F0B", "#4F6BED"]


def random_color() -> str:
    return random.choice(COLORS)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def check_password(password: str, hashed: str) -> bool:
    return bool(hashed) and bcrypt.checkpw(password.encode(), hashed.encode())


def make_token(user_id: str) -> str:
    return jwt.encode({"sub": user_id, "exp": int(time.time()) + TOKEN_DAYS * 86400}, SECRET, algorithm=ALGORITHM)


def public_user(u: dict) -> dict:
    """What the website is allowed to see about a user (never the password)."""
    return {"name": u["name"], "email": u["email"], "color": u.get("color")}


def current_user(authorization: str = Header(None)) -> dict:
    """FastAPI dependency: reads 'Authorization: Bearer <token>' and returns the user."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Please sign in")
    try:
        data = jwt.decode(authorization[7:], SECRET, algorithms=[ALGORITHM])
        user = db.users.find_one({"_id": ObjectId(data["sub"])})
    except Exception:
        raise HTTPException(401, "Your session is not valid. Please sign in again")
    if not user:
        raise HTTPException(401, "User not found")
    return user
