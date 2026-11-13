"""MongoDB connection, with a safe fallback.

If MongoDB is not reachable (for example you have not created the Atlas database yet),
the backend STILL STARTS and keeps the data in memory (using "mongomock").
Data kept in memory is LOST when the backend restarts.
For the real demo, put your connection string in .env as MONGO_URI.

Two collections:
users     { _id, name, email (unique), password_hash, color, created_at }
analyses  { _id = "VL-...", user_id, car, at, R, soc, T, c, soh, rul, range, kwh, anomalies }
"""
import os

from pymongo import ASCENDING, DESCENDING, MongoClient

URI = os.getenv("MONGO_URI", "").strip()
NAME = os.getenv("MONGO_DB", "voltlens")
USING_MEMORY = False


def _connect():
    global USING_MEMORY
    # Only try the real database if MONGO_URI was changed from the example text.
    if URI and "<password>" not in URI and "myuser" not in URI:
        try:
            client = MongoClient(URI, serverSelectionTimeoutMS=5000)
            client.admin.command("ping")
            print("Connected to MongoDB.")
            return client
        except Exception as error:
            print("WARNING: could not connect to MongoDB:", error)
    import mongomock

    USING_MEMORY = True
    print("WARNING: using an in-memory database. Data is lost when the backend restarts.")
    print("         Add a real MONGO_URI to backend/.env to use MongoDB.")
    return mongomock.MongoClient()


client = _connect()
db = client[NAME]

users = db["users"]
analyses = db["analyses"]

# Indexes make searches fast and stop two users having the same email.
users.create_index([("email", ASCENDING)], unique=True)
analyses.create_index([("user_id", ASCENDING), ("at", DESCENDING)])


def ping() -> bool:
    """True if the database answers."""
    if USING_MEMORY:
        return True
    try:
        client.admin.command("ping")
        return True
    except Exception:
        return False
