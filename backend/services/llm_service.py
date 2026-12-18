import json
import math
import random
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

from flask import current_app
from google import genai
from google.genai import types
import httpx
from sqlalchemy import func

from extensions import db
from models import GeminiUsageGate, LlmCallLog
from services.prompts import (
    QUESTION_CHUNK_SCHEMA,
    SYLLABUS_SCHEMA,
    question_chunk_prompt,
    syllabus_prompt,
)

_request_lock = threading.Lock()
_last_gemini_call = 0.0
_MAX_AUTOMATIC_RETRIES = 5
_MAX_RETRY_AFTER_SECONDS = 2_147_483_647


class GeminiNotConfigured(Exception):
    pass


class GeminiResponseError(Exception):
    def __init__(self, message, category="provider_error", http_status=None, retry_after_seconds=None):
        super().__init__(message)
        self.category = category
        self.http_status = http_status
        self.retry_after_seconds = retry_after_seconds


class GeminiRateLimited(GeminiResponseError):
    """Provider rate limit; generation should pause and resume later."""

    def __init__(self, message, http_status=429, retry_after_seconds=None):
        super().__init__(
            message,
            category="provider_rate_limited",
            http_status=http_status,
            retry_after_seconds=retry_after_seconds,
        )


class GeminiBudgetExceeded(Exception):
    """The local daily request budget has been used for the current quota day."""

    def __init__(self, message, category="application_daily_request_budget_exhausted"):
        super().__init__(message)
        self.category = category


class GeminiConcurrencyLimit(Exception):
    """The shared provider slot remained busy beyond the bounded wait."""

    category = "provider_concurrency_limit"


class GeminiInputTooLarge(Exception):
    """Input exceeds the explicitly configured request-size safety bound."""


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


def _utc_naive(value=None):
    value = value or datetime.now(timezone.utc)
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def safe_exception_detail(error, limit=500):
    """Return useful diagnostic text with common API credential forms removed."""
    detail = str(error or type(error).__name__)
    detail = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[REDACTED_API_KEY]", detail)
    detail = re.sub(
        r"(?i)(api[_ -]?key|authorization|access[_ -]?token)(\s*[:=]\s*)[^\s,;&]+",
        r"\1\2[REDACTED]",
        detail,
    )
    detail = re.sub(r"(?i)([?&](?:key|api_key)=)[^&\s]+", r"\1[REDACTED]", detail)
    return detail[:limit]


def _provider_error_category(error, status):
    if status == 429:
        return "provider_rate_limited"
    if status in {500, 502, 503, 504}:
        return "provider_transient_http_error"
    if status == 408:
        return "provider_timeout"
    if status in {400, 401, 403, 404}:
        return "provider_request_or_configuration_error"
    if isinstance(error, (httpx.TimeoutException, TimeoutError)):
        return "provider_timeout"
    if isinstance(error, (httpx.NetworkError, httpx.RequestError, ConnectionError)):
        return "provider_network_error"
    if isinstance(error, (json.JSONDecodeError, ValueError)):
        return "provider_invalid_response"
    return "provider_error"


def _reserve_request_once(
    purpose,
    prompt,
    user_id=None,
    is_retry=False,
    attempt_no=1,
    syllabus_id=None,
    generation_job_id=None,
):
    """Atomically reserve a provider slot and budgets for one actual attempt."""
    global _last_gemini_call
    with _request_lock:
        minimum_gap = max(0, float(current_app.config.get("LLM_MIN_SECONDS_BETWEEN_CALLS", 6)))
        delay = minimum_gap - (time.monotonic() - _last_gemini_call)
        if delay > 0:
            time.sleep(delay)

        now = _utc_naive()
        timeout_seconds = max(1, int(current_app.config.get("LLM_REQUEST_TIMEOUT_MS", 90000)) // 1000)
        stale_before = now - timedelta(seconds=timeout_seconds + 60)
        gate = GeminiUsageGate.query.filter_by(id=1).with_for_update().first()
        if gate is None:
            gate = GeminiUsageGate(id=1, touched_at=now)
            db.session.add(gate)
            db.session.flush()

        # Release slots left behind by a killed worker only after its bounded
        # provider timeout plus grace period has elapsed.
        stale_attempts = LlmCallLog.query.filter(
            LlmCallLog.finished_at.is_(None),
            LlmCallLog.started_at.is_not(None),
            LlmCallLog.started_at < stale_before,
        ).all()
        for stale in stale_attempts:
            stale.ok = False
            stale.error = "attempt_timeout"
            stale.provider_error_code = "attempt_timeout"
            stale.finished_at = now
            stale.duration_ms = max(0, int((now - stale.started_at).total_seconds() * 1000))
            if stale.usage_quality == "unavailable":
                stale.usage_quality = "estimated"

        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        daily_requests = LlmCallLog.query.filter(
            LlmCallLog.created_at >= midnight,
            LlmCallLog.created_at < midnight + timedelta(days=1),
        ).count()
        daily_tokens = db.session.query(func.coalesce(func.sum(LlmCallLog.reserved_tokens), 0)).filter(
            LlmCallLog.created_at >= midnight,
            LlmCallLog.created_at < midnight + timedelta(days=1),
        ).scalar() or 0
        # Legacy attempts created before started_at/finished_at were added are
        # completed records, not active provider calls. New reservations always
        # set started_at before dispatch.
        active_calls = LlmCallLog.query.filter(
            LlmCallLog.finished_at.is_(None), LlmCallLog.started_at.is_not(None)
        ).count()
        request_budget = max(0, int(current_app.config.get("LLM_DAILY_REQUEST_BUDGET", 15)))
        token_budget = max(0, int(current_app.config.get("LLM_DAILY_TOKEN_BUDGET", 0)))
        concurrency_limit = max(1, int(current_app.config.get("LLM_MAX_CONCURRENT_REQUESTS", 1)))
        estimated_input = max(1, math.ceil(len(prompt) / 4))
        output_limit = max(1, int(current_app.config.get("LLM_MAX_OUTPUT_TOKENS", 4096)))
        reservation = estimated_input + output_limit

        if request_budget and daily_requests >= request_budget:
            db.session.rollback()
            raise GeminiBudgetExceeded(
                "The application's daily provider-request budget is exhausted.",
                category="application_daily_request_budget_exhausted",
            )
        if token_budget and daily_tokens + reservation > token_budget:
            db.session.rollback()
            raise GeminiBudgetExceeded(
                "The application's estimated daily token budget is exhausted.",
                category="application_daily_token_budget_exhausted",
            )
        if active_calls >= concurrency_limit:
            db.session.rollback()
            raise GeminiConcurrencyLimit("The configured concurrent provider-request limit is active.")

        attempt = LlmCallLog(
            purpose=purpose,
            model=current_app.config["GEMINI_MODEL"],
            ok=False,
            user_id=user_id,
            is_retry=is_retry,
            attempt_no=attempt_no,
            syllabus_id=syllabus_id,
            generation_job_id=generation_job_id,
            prompt_tokens=None,
            input_tokens=None,
            estimated_input_tokens=estimated_input,
            reserved_tokens=reservation,
            usage_quality="unavailable",
            created_at=now,
            started_at=now,
        )
        db.session.add(attempt)
        gate.touched_at = now
        db.session.commit()
        _last_gemini_call = time.monotonic()
        return attempt.id


def _reserve_request(
    purpose,
    prompt,
    user_id=None,
    is_retry=False,
    attempt_no=1,
    syllabus_id=None,
    generation_job_id=None,
):
    """Wait briefly for the shared slot instead of rejecting competing work.

    Every provider operation uses this path. The database reservation remains
    the cross-process concurrency guard; waiting requests do not consume budget
    or create usage rows until they actually reserve a provider attempt.
    """
    wait_seconds = min(
        600.0,
        max(0.0, float(current_app.config.get("LLM_CONCURRENCY_WAIT_SECONDS", 120))),
    )
    poll_seconds = max(0.05, float(current_app.config.get("LLM_CONCURRENCY_POLL_SECONDS", 0.25)))
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            return _reserve_request_once(
                purpose,
                prompt,
                user_id=user_id,
                is_retry=is_retry,
                attempt_no=attempt_no,
                syllabus_id=syllabus_id,
                generation_job_id=generation_job_id,
            )
        except GeminiConcurrencyLimit:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(poll_seconds, remaining))


def _finish_request(
    log_id,
    ok,
    response=None,
    error=None,
    http_status=None,
    retry_after_seconds=None,
):
    usage = getattr(response, "usage_metadata", None)
    log = db.session.get(LlmCallLog, log_id)
    if log is None:
        return
    now = _utc_naive()
    log.ok = ok
    log.http_status = http_status
    actual_input = getattr(usage, "prompt_token_count", None) if usage is not None else None
    actual_output = getattr(usage, "candidates_token_count", None) if usage is not None else None
    actual_total = getattr(usage, "total_token_count", None) if usage is not None else None
    log.prompt_tokens = actual_input
    log.input_tokens = actual_input if actual_input is not None else log.estimated_input_tokens
    log.output_tokens = actual_output
    log.total_tokens = actual_total
    all_exact = actual_input is not None and actual_output is not None and actual_total is not None
    log.usage_quality = "exact" if all_exact else (
        "estimated" if usage is not None or log.estimated_input_tokens is not None else "unavailable"
    )
    if actual_total is not None:
        log.reserved_tokens = actual_total
    log.finished_at = now
    if log.started_at:
        log.duration_ms = max(0, int((now - log.started_at).total_seconds() * 1000))
    # Keep provider text out of logs; it can contain request or account data.
    log.error = str(error)[:500] if error else None
    log.provider_error_code = str(http_status) if http_status is not None else (str(error) if error else None)
    log.retry_after_seconds = retry_after_seconds
    db.session.commit()


def _http_status(error):
    status = getattr(error, "code", None) or getattr(error, "status_code", None)
    response = getattr(error, "response", None)
    status = status or getattr(response, "status_code", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _retry_after_seconds(error):
    """Read a numeric or HTTP-date Retry-After header without trusting its size."""
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    value = headers.get("Retry-After")
    if value is None:
        return None
    try:
        seconds = int(math.ceil(float(value.strip())))
        return min(_MAX_RETRY_AFTER_SECONDS, max(0, seconds))
    except (AttributeError, TypeError, ValueError, OverflowError):
        pass
    try:
        retry_at = parsedate_to_datetime(value)
        if retry_at.tzinfo is None:
            retry_at = retry_at.replace(tzinfo=timezone.utc)
        seconds = int(math.ceil((retry_at - datetime.now(timezone.utc)).total_seconds()))
        return min(_MAX_RETRY_AFTER_SECONDS, max(0, seconds))
    except (TypeError, ValueError, OverflowError):
        return None


def generate_structured_json(
    prompt,
    response_schema,
    purpose,
    user_id=None,
    syllabus_id=None,
    generation_job_id=None,
):
    """Call Gemini only from an explicit service invocation, never at import time."""
    api_key = current_app.config.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise GeminiNotConfigured("Gemini is not configured. Set GEMINI_API_KEY in backend/.env to enable analysis.")

    input_limit = max(1, int(current_app.config.get("LLM_MAX_INPUT_CHARS", 300000)))
    if len(prompt) > input_limit:
        raise GeminiInputTooLarge(
            f"This request exceeds the configured input-size limit ({input_limit} characters)."
        )

    try:
        client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                timeout=max(1000, int(current_app.config.get("LLM_REQUEST_TIMEOUT_MS", 90000))),
                # SDK 2.28.0 defines attempts as total attempts; 1 disables its
                # hidden retry loop so each paid call is budgeted and logged here.
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )
    except Exception as error:
        detail = safe_exception_detail(error)
        current_app.logger.error(
            "Gemini client initialization failed category=client_configuration_error model=%s exception=%s detail=%s",
            current_app.config.get("GEMINI_MODEL", "unknown"), type(error).__name__, detail,
        )
        raise GeminiResponseError(
            "Gemini client initialization failed.", category="client_configuration_error"
        ) from error
    maximum_retries = min(
        _MAX_AUTOMATIC_RETRIES,
        max(0, int(current_app.config.get("LLM_MAX_RETRIES", 1))),
    )
    maximum_attempts = maximum_retries + 1
    last_status = None
    for attempt in range(maximum_attempts):
        attempt_no = attempt + 1
        log_id = _reserve_request(
            purpose,
            prompt,
            user_id=user_id,
            is_retry=attempt > 0,
            attempt_no=attempt_no,
            syllabus_id=syllabus_id,
            generation_job_id=generation_job_id,
        )
        response = None
        started = time.monotonic()
        try:
            response = client.models.generate_content(
                model=current_app.config["GEMINI_MODEL"],
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_json_schema=response_schema,
                    max_output_tokens=max(1, int(current_app.config.get("LLM_MAX_OUTPUT_TOKENS", 4096))),
                ),
            )
            parsed = getattr(response, "parsed", None)
            result = parsed if isinstance(parsed, dict) else json.loads(response.text or "")
            _finish_request(log_id, True, response=response)
            return result
        except Exception as error:
            status = _http_status(error)
            last_status = status
            category = _provider_error_category(error, status)
            retry_after = _retry_after_seconds(error)
            detail = safe_exception_detail(error)
            duration_ms = max(0, int((time.monotonic() - started) * 1000))
            current_app.logger.warning(
                "Gemini attempt failed purpose=%s model=%s syllabus_id=%s generation_job_id=%s attempt=%s is_retry=%s category=%s status=%s duration_ms=%s exception=%s detail=%s",
                purpose,
                current_app.config.get("GEMINI_MODEL", "unknown"),
                syllabus_id,
                generation_job_id,
                attempt_no,
                attempt > 0,
                category,
                status,
                duration_ms,
                type(error).__name__,
                detail,
            )
            _finish_request(
                log_id,
                False,
                response=response,
                error=category,
                http_status=status,
                retry_after_seconds=retry_after,
            )
            # 429 commonly means the provider quota or rate limit is exhausted.
            # Surface it immediately; only transient server/network failures retry.
            if status == 429:
                raise GeminiRateLimited(
                    "Gemini rate limit or quota was reached.",
                    retry_after_seconds=retry_after,
                ) from error
            retryable = status in {408, 500, 502, 503, 504} or isinstance(
                error,
                (httpx.TimeoutException, httpx.NetworkError, httpx.RequestError, TimeoutError, ConnectionError),
            )
            if not retryable or attempt + 1 >= maximum_attempts:
                raise GeminiResponseError(
                    "Gemini request failed or returned invalid JSON.",
                    category=category,
                    http_status=status,
                    retry_after_seconds=retry_after,
                ) from error
            maximum_delay = min(
                300.0,
                max(0.0, float(current_app.config.get("LLM_RETRY_MAX_DELAY_SECONDS", 30))),
            )
            if retry_after is not None and retry_after > maximum_delay:
                # Do not violate a longer provider Retry-After to force an
                # automatic retry. Surface the safe delay so the caller can retry.
                raise GeminiResponseError(
                    "Gemini asked the application to retry later.",
                    category=category,
                    http_status=status,
                    retry_after_seconds=retry_after,
                ) from error
            base_delay = max(0.0, float(current_app.config.get("LLM_RETRY_BASE_DELAY_SECONDS", 2)))
            jitter_ceiling = min(base_delay * (2 ** attempt), maximum_delay)
            delay = random.uniform(0, jitter_ceiling)
            if retry_after is not None:
                delay = max(delay, retry_after)
            time.sleep(delay)

    raise GeminiResponseError(
        "Gemini retry limit was reached.",
        category="provider_transient_http_error",
        http_status=last_status,
    )


def extract_syllabus_structure(subject_name, extracted_text, user_id=None, syllabus_id=None):
    return generate_structured_json(
        syllabus_prompt(subject_name, extracted_text),
        SYLLABUS_SCHEMA,
        "syllabus",
        user_id=user_id,
        syllabus_id=syllabus_id,
    )


def generate_question_chunk(
    subject_name,
    topic_name,
    type_group,
    difficulty,
    count,
    language,
    user_id=None,
    generation_job_id=None,
):
    return generate_structured_json(
        question_chunk_prompt(subject_name, topic_name, type_group, difficulty, count, language),
        QUESTION_CHUNK_SCHEMA,
        "questions",
        user_id=user_id,
        generation_job_id=generation_job_id,
    )
