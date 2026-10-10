import json
import threading
import time
from datetime import datetime, timedelta, timezone

from flask import current_app
from google import genai
from google.genai import types
from sqlalchemy import func

from extensions import db
from models import LlmCallLog
from services.prompts import (
    QUESTION_CHUNK_SCHEMA,
    SYLLABUS_SCHEMA,
    question_chunk_prompt,
    syllabus_prompt,
)

_request_lock = threading.Lock()
_last_gemini_call = 0.0


class GeminiNotConfigured(Exception):
    pass


class GeminiResponseError(Exception):
    pass


class GeminiRateLimited(GeminiResponseError):
    """Provider rate limit; generation should pause and resume later."""


class GeminiBudgetExceeded(Exception):
    """The local daily request budget has been used for the current quota day."""


def _quota_window_start_utc(now=None):
    """Return naive UTC midnight boundary for Google's Pacific-time RPD day."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now_utc = now.astimezone(timezone.utc)

    # US Pacific DST boundaries (second Sunday in March, first Sunday in
    # November). Using UTC instants avoids requiring OS timezone data on Windows.
    year = now_utc.year
    march_first = datetime(year, 3, 1)
    second_sunday_march = 1 + (6 - march_first.weekday()) % 7 + 7
    november_first = datetime(year, 11, 1)
    first_sunday_november = 1 + (6 - november_first.weekday()) % 7
    dst_start_utc = datetime(year, 3, second_sunday_march, 10, tzinfo=timezone.utc)
    dst_end_utc = datetime(year, 11, first_sunday_november, 9, tzinfo=timezone.utc)
    offset = timedelta(hours=-7 if dst_start_utc <= now_utc < dst_end_utc else -8)
    local_date = (now_utc + offset).date()
    local_midnight = datetime.combine(local_date, datetime.min.time())
    return (local_midnight - offset).replace(tzinfo=None)


def _reserve_request(purpose):
    """Persist an attempted call before sending it so failures consume budget."""
    global _last_gemini_call
    with _request_lock:
        minimum_gap = max(0, float(current_app.config.get("LLM_MIN_SECONDS_BETWEEN_CALLS", 6)))
        delay = minimum_gap - (time.monotonic() - _last_gemini_call)
        if delay > 0:
            time.sleep(delay)

        window_start = _quota_window_start_utc()
        budget = max(1, int(current_app.config.get("LLM_DAILY_REQUEST_BUDGET", 15)))
        used = LlmCallLog.query.filter(
            LlmCallLog.created_at >= window_start,
        ).count()
        if used >= budget:
            raise GeminiBudgetExceeded(
                "The application's daily Gemini request budget is exhausted. Generation is paused until the next quota day (midnight Pacific Time). This budget is not a live reading of Google's project-wide usage."
            )

        attempt = LlmCallLog(
            purpose=purpose,
            model=current_app.config["GEMINI_MODEL"],
            ok=False,
            error="Request started; provider response is pending.",
        )
        db.session.add(attempt)
        db.session.commit()
        _last_gemini_call = time.monotonic()
        return attempt.id


def _finish_request(log_id, ok, response=None, error=None, http_status=None):
    usage = getattr(response, "usage_metadata", None)
    log = db.session.get(LlmCallLog, log_id)
    if log is None:
        return
    log.ok = ok
    log.http_status = http_status
    log.prompt_tokens = getattr(usage, "prompt_token_count", None)
    log.output_tokens = getattr(usage, "candidates_token_count", None)
    # Keep provider text out of logs; it can contain request or account data.
    log.error = str(error)[:500] if error else None
    db.session.commit()


def _http_status(error):
    status = getattr(error, "code", None) or getattr(error, "status_code", None)
    if isinstance(status, int):
        return status
    response = getattr(error, "response", None)
    status = getattr(response, "status_code", None)
    return status if isinstance(status, int) else None


def generate_structured_json(prompt, response_schema, purpose):
    """Call Gemini only from an explicit service invocation, never at import time."""
    api_key = current_app.config.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiNotConfigured("Gemini is not configured. Set GEMINI_API_KEY in backend/.env to enable analysis.")

    client = genai.Client(api_key=api_key)
    maximum_retries = max(1, int(current_app.config.get("LLM_MAX_RETRIES", 5)))
    for attempt in range(maximum_retries):
        log_id = _reserve_request(purpose)
        response = None
        try:
            response = client.models.generate_content(
                model=current_app.config["GEMINI_MODEL"],
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_json_schema=response_schema,
                ),
            )
            parsed = getattr(response, "parsed", None)
            result = parsed if isinstance(parsed, dict) else json.loads(response.text or "")
            _finish_request(log_id, True, response=response)
            return result
        except Exception as error:
            status = _http_status(error)
            _finish_request(
                log_id,
                False,
                response=response,
                error=type(error).__name__,
                http_status=status,
            )
            if status == 429:
                raise GeminiRateLimited(
                    "Google rate-limited this request. Generation is paused and can resume later."
                ) from error
            if status not in {500, 502, 503, 504} or attempt + 1 >= maximum_retries:
                raise GeminiResponseError("Gemini request failed or returned invalid JSON.") from error
            time.sleep(min(2 ** attempt, 30))

    raise GeminiResponseError("Gemini retry limit was reached.")


def extract_syllabus_structure(subject_name, extracted_text):
    return generate_structured_json(
        syllabus_prompt(subject_name, extracted_text), SYLLABUS_SCHEMA, "syllabus"
    )


def generate_question_chunk(subject_name, topic_name, type_group, difficulty, count, language):
    return generate_structured_json(
        question_chunk_prompt(subject_name, topic_name, type_group, difficulty, count, language),
        QUESTION_CHUNK_SCHEMA,
        "questions",
    )
