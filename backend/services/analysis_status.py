from datetime import datetime, timedelta, timezone

from flask import current_app
from sqlalchemy.exc import SQLAlchemyError

from extensions import db


def analysis_lease_seconds():
    timeout = max(1, int(current_app.config.get("LLM_REQUEST_TIMEOUT_MS", 90000)) // 1000)
    retries = max(0, int(current_app.config.get("LLM_MAX_RETRIES", 1)))
    min_gap = max(0, int(current_app.config.get("LLM_MIN_SECONDS_BETWEEN_CALLS", 6)))
    backoff = max(0, float(current_app.config.get("LLM_RETRY_BASE_DELAY_SECONDS", 2)))
    slot_wait = max(0, float(current_app.config.get("LLM_CONCURRENCY_WAIT_SECONDS", 120)))
    # Keep recovery later than the longest configured sequence of bounded calls.
    worst_case = (
        (timeout + min_gap + backoff * (2 ** retries) + slot_wait) * (retries + 1)
        + 30
    )
    return max(int(current_app.config.get("SYLLABUS_ANALYSIS_LEASE_SECONDS", 300)), int(worst_case))


def recover_stale_analysis(syllabus):
    if syllabus.analysis_status != "running":
        return False
    started_at = syllabus.analysis_started_at
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=analysis_lease_seconds())
    if started_at is not None and started_at >= cutoff:
        return False
    syllabus.analysis_status = "failed"
    syllabus.analysis_error = "Analysis stopped before a result could be saved. You can safely retry."
    try:
        db.session.commit()
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.exception("Unable to recover stale syllabus analysis %s", syllabus.id)
        return False
    current_app.logger.warning("Recovered stale syllabus analysis %s as failed", syllabus.id)
    return True
