"""Entry point.

- Locally:  uv run python main.py
- Vercel:   imports `app` from this file (serverless FastAPI).
"""
from app.database import init_db
from app.fast_api_app import app  # noqa: F401  (Vercel looks for `app` here)

# Serverless platforms may skip the ASGI lifespan, so make sure tables exist on import.
init_db()

if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app.fast_api_app:app", host="0.0.0.0", port=8000, reload=True)
