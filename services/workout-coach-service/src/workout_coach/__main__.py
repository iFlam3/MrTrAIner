"""Arranque del servicio: python -m workout_coach (HOST y PORT del entorno)."""

import logging
import os

import uvicorn

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
uvicorn.run("workout_coach.app:create_app", factory=True, host=os.environ.get("HOST", "127.0.0.1"),
            port=int(os.environ.get("PORT", "8000")), server_header=False)
