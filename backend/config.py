import os
from pathlib import Path
from datetime import timedelta

from dotenv import load_dotenv


load_dotenv(Path(__file__).resolve().with_name(".env"))


class Config:
    """Shared Flask settings loaded from backend/.env when present."""

    DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    SECRET_KEY = os.getenv("JWT_SECRET_KEY")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")
    JWT_ACCESS_TOKEN_EXPIRES = timedelta(hours=8)
    SQLALCHEMY_DATABASE_URI = os.getenv("DATABASE_URL")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    USE_DEMO_AI = os.getenv("USE_DEMO_AI", "false").lower() == "true"
    CORS_ORIGINS = [
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173",
        ).split(",")
        if origin.strip()
    ]
    MAX_SYLLABUS_FILE_SIZE = 10 * 1024 * 1024
    MAX_CONTENT_LENGTH = MAX_SYLLABUS_FILE_SIZE + 1024 * 1024
    UPLOAD_FOLDER = str(Path(__file__).resolve().parent / "uploads")
    LLM_DAILY_REQUEST_BUDGET = int(os.getenv("LLM_DAILY_REQUEST_BUDGET", "150"))
    LLM_MIN_SECONDS_BETWEEN_CALLS = float(os.getenv("LLM_MIN_SECONDS_BETWEEN_CALLS", "6"))
    LLM_DAILY_TOKEN_BUDGET = int(os.getenv("LLM_DAILY_TOKEN_BUDGET", "0"))
    LLM_MAX_CONCURRENT_REQUESTS = int(os.getenv("LLM_MAX_CONCURRENT_REQUESTS", "1"))
    LLM_MAX_OUTPUT_TOKENS = int(os.getenv("LLM_MAX_OUTPUT_TOKENS", "8192"))
    LLM_MAX_INPUT_CHARS = int(os.getenv("LLM_MAX_INPUT_CHARS", "300000"))
    LLM_REQUEST_TIMEOUT_MS = int(os.getenv("LLM_REQUEST_TIMEOUT_MS", "90000"))
    LLM_MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "1"))
    LLM_RETRY_BASE_DELAY_SECONDS = float(os.getenv("LLM_RETRY_BASE_DELAY_SECONDS", "2"))
    LLM_RETRY_MAX_DELAY_SECONDS = float(os.getenv("LLM_RETRY_MAX_DELAY_SECONDS", "30"))
    LLM_CONCURRENCY_WAIT_SECONDS = float(os.getenv("LLM_CONCURRENCY_WAIT_SECONDS", "120"))
    LLM_CONCURRENCY_POLL_SECONDS = float(os.getenv("LLM_CONCURRENCY_POLL_SECONDS", "0.25"))
    SYLLABUS_ANALYSIS_LEASE_SECONDS = int(os.getenv("SYLLABUS_ANALYSIS_LEASE_SECONDS", "300"))
    GENERATION_JOB_LEASE_SECONDS = int(os.getenv("GENERATION_JOB_LEASE_SECONDS", "300"))
    SYLLABUS_ANALYSIS_BACKGROUND = os.getenv("SYLLABUS_ANALYSIS_BACKGROUND", "true").lower() == "true"
    GEMINI_MAX_QUESTIONS_PER_CHUNK = 20
    MIN_QUESTIONS_PER_LEVEL = 20
    MAX_QUESTIONS_PER_LEVEL = 40
    QUESTION_COUNT_OPTIONS = (20, 25, 30, 35, 40)
    PASS_PERCENT = 70
    SET_DIFFICULTY_MODE = os.getenv("SET_DIFFICULTY_MODE", "progressive").strip().lower()
    SET2_MODERATE_COUNT = int(os.getenv("SET2_MODERATE_COUNT", "15"))
    ADAPTIVE_WRONG_THRESHOLD = int(os.getenv("ADAPTIVE_WRONG_THRESHOLD", "5"))
    PRACTICE_ACCURACY_THRESHOLD = float(os.getenv("PRACTICE_ACCURACY_THRESHOLD", "0.70"))
    DIFFICULTY_MIX_WEIGHTS = (70, 20, 10)
    MCQ_TIME_LIMIT_SECONDS = 180
    COMPLEX_TIME_LIMIT_SECONDS = 300
    WRITE_CODE_TIME_LIMIT_SECONDS = 600
