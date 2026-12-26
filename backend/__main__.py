"""Production:   python -m backend            (one process: FastAPI + built React app, http://127.0.0.1:8000)
Development:  python -m backend --dev      (API only with auto-reload; run `npm run dev` in frontend/ separately)"""
from __future__ import annotations

import os
import sys

import uvicorn

if __name__ == "__main__":
    dev = "--dev" in sys.argv
    host = os.environ.get("APP_HOST", "127.0.0.1")
    port = int(os.environ.get("APP_PORT", "8000"))
    if dev:
        os.environ.setdefault("APP_DEV_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    uvicorn.run("backend.api.main:app", host=host, port=port, reload=dev, log_level="info")
