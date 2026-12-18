# Gemini usage controls

All Gemini calls go through `services/llm_service.py`; syllabus analysis and question generation use the same model and database-backed concurrency guard. Syllabus analysis runs in a background thread after the authenticated request atomically claims the syllabus; the stored `running` state survives browser disconnects, and status polling never calls Gemini. A stale `running` analysis is changed to retryable `failed` while preserving the extracted text.

The following settings are read from the process environment (normally `backend/.env`) and have safe defaults in `config.py`:

| Setting | Default | Meaning |
| --- | ---: | --- |
| `GEMINI_MODEL` | `gemini-2.5-flash` | Model used by all current Gemini features |
| `LLM_DAILY_REQUEST_BUDGET` | `150` | Application-wide cap counting every provider attempt, including retries; `0` disables this local cap |
| `LLM_DAILY_TOKEN_BUDGET` | `0` | Application-wide UTC-day token cap; `0` disables it |
| `LLM_MAX_CONCURRENT_REQUESTS` | `1` | Maximum active calls across app workers |
| `LLM_MAX_OUTPUT_TOKENS` | `8192` | Per-request output token ceiling, passed to Gemini |
| `LLM_MAX_INPUT_CHARS` | `300000` | Rejects larger prompt input; syllabus text is not silently truncated |
| `LLM_REQUEST_TIMEOUT_MS` | `90000` | Timeout per provider attempt |
| `LLM_MAX_RETRIES` | `1` | Additional attempts (hard-capped at 5) after transient 5xx or network/timeout errors; 429 quota/rate responses and permanent errors stop immediately |
| `LLM_RETRY_BASE_DELAY_SECONDS` | `2` | Exponential retry delay base, with full jitter |
| `LLM_RETRY_MAX_DELAY_SECONDS` | `30` | Maximum automatic retry delay; a longer provider `Retry-After` is surfaced instead of retried early |
| `LLM_CONCURRENCY_WAIT_SECONDS` | `120` | Maximum time a request waits for the shared provider slot before returning a safe concurrency error |
| `LLM_CONCURRENCY_POLL_SECONDS` | `0.25` | Poll interval while waiting for the shared provider slot |
| `LLM_MIN_SECONDS_BETWEEN_CALLS` | `6` | Minimum spacing between dispatches in a worker |
| `SYLLABUS_ANALYSIS_BACKGROUND` | `true` | Run explicit syllabus analysis outside the HTTP request; set false only for synchronous integrations or tests |
| `SYLLABUS_ANALYSIS_LEASE_SECONDS` | `300` | Minimum time before stale analysis recovery; actual lease is raised to cover configured request bounds |
| `GENERATION_JOB_LEASE_SECONDS` | `300` | Minimum time before stale question-generation recovery; likewise raised for request bounds |

When Gemini supplies usage metadata, logs store input, output, and total token counts as exact. If it does not, input is estimated from prompt characters, reserved tokens remain conservative, and the record is marked estimated; output and total remain unknown. An application reservation is not the same as provider billing/quota usage. The local counters cover only calls made through this backend, use UTC days, and cannot see other apps or calls made directly against the Google AI Studio project. Google dashboard metrics can therefore differ.

The backend uses `google-genai` 2.28.0's documented `HttpRetryOptions.attempts` as the total attempt count. It sets this to `1` so SDK retries cannot bypass the application's daily budget or attempt log. Every actual attempt records its 1-based attempt number, retry flag, model, provider status/category, duration, and the related syllabus or generation job when available. Requests wait for the existing shared slot instead of immediately failing when another Gemini operation is active; waiting itself does not consume a provider-attempt budget.

The teacher-only `GET /api/analytics/teacher/llm-usage` endpoint reports application records for `start_date` and `end_date` (`YYYY-MM-DD`, UTC, at most 90 days). It omits user identities. Old logs cannot be reconstructed: their missing token fields remain unknown and Google dashboard history is not imported.

After deploying the migration, run `flask db upgrade` from `backend` before starting the updated application. No live Gemini call is needed to apply it.
