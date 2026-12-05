import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def env_int(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


def env_float(name, default):
    try:
        return float(os.getenv(name, str(default)))
    except (TypeError, ValueError):
        return default


class Config:
    SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "local-development-key-change-me")

    # Vercel's filesystem is read-only except /tmp, and /tmp is wiped
    # between cold starts, so data there is temporary.
    DATABASE_PATH = os.getenv(
        "DATABASE_PATH",
        "/tmp/chatbot.db" if os.getenv("VERCEL")
        else str(BASE_DIR / "database" / "chatbot.db")
    )

    GEMINI_API_KEY = (
        os.getenv("GEMINI_API_KEY")
        or os.getenv("Gemini_Api_key")
    )

    # Start with a fast, economical model.
    GEMINI_MODEL = os.getenv(
        "GEMINI_MODEL",
        "gemini-3.5-flash-lite"
    )

    # Optional comma-separated model IDs to try right after GEMINI_MODEL.
    GEMINI_FALLBACK_MODELS = [
        item.strip()
        for item in os.getenv("GEMINI_FALLBACK_MODELS", "").split(",")
        if item.strip()
    ]

    # Timeout applies to each individual model attempt.
    GEMINI_TIMEOUT_MS = env_int("GEMINI_TIMEOUT_MS", 20000)

    # Refresh the available-model list periodically.
    GEMINI_MODEL_CACHE_SECONDS = env_int("GEMINI_MODEL_CACHE_SECONDS", 900)

    # Maximum number of different models tried for ONE answer.
    MAX_MODEL_ATTEMPTS = env_int("GEMINI_MAX_MODEL_ATTEMPTS", 4)

    # NEW: how many times the SAME model is retried after a temporary
    # problem (rate limit 429, server busy 5xx, timeout). Authentication and
    # invalid-request errors are never retried.
    GEMINI_RETRIES_PER_MODEL = env_int("GEMINI_RETRIES_PER_MODEL", 1)

    # NEW: first wait before a retry (seconds). It doubles each time.
    GEMINI_RETRY_BASE_DELAY = env_float("GEMINI_RETRY_BASE_DELAY", 1.0)

    # NEW: the most time (seconds) all attempts for one answer may take.
    # Keep it below the browser's first-response wait (75 s).
    GEMINI_TOTAL_BUDGET_SECONDS = env_int("GEMINI_TOTAL_BUDGET_SECONDS", 60)

    MAX_OUTPUT_TOKENS = env_int("GEMINI_MAX_OUTPUT_TOKENS", 1200)

    # NEW: how many earlier messages are sent to Gemini (one place only).
    HISTORY_MESSAGES = env_int("HISTORY_MESSAGES", 20)

    # NEW: a stuck "answer in progress" marker is ignored after this long.
    STREAM_LOCK_SECONDS = env_int("STREAM_LOCK_SECONDS", 75)

    DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"
