"""Standalone, one-request Gemini diagnostic probe.

Run from any directory with the backend virtualenv, for example:
    python backend/scripts/gemini_probe.py --test A
    python backend/scripts/gemini_probe.py --list-models

Each invocation performs at most one Gemini request. The default is Test A.
"""

import argparse
import os
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types


BACKEND_DIR = Path(__file__).resolve().parents[1]
load_dotenv(BACKEND_DIR / ".env")
sys.path.insert(0, str(BACKEND_DIR))

from services.prompts import SYLLABUS_SCHEMA, syllabus_prompt  # noqa: E402


DUMMY_SYLLABUS = """Unit 1: Foundations
- Variables and data types
- Input and output
- Conditional statements

Unit 2: Data and iteration
- Lists and dictionaries
- Loops and iteration
- Basic searching and sorting

Unit 3: Functions and testing
- Function design
- Error handling
- Unit testing
"""

TEST_NAMES = ("A", "B", "C", "D", "E")


def _status_code(error):
    status = getattr(error, "code", None) or getattr(error, "status_code", None)
    response = getattr(error, "response", None)
    status = status or getattr(response, "status_code", None)
    try:
        return int(status) if status is not None else None
    except (TypeError, ValueError):
        return None


def _usage_value(usage, *names):
    for name in names:
        value = getattr(usage, name, None) if usage is not None else None
        if value is not None:
            return value
    return None


def _request_config(test_name):
    if test_name == "A":
        return None
    config = {"response_mime_type": "application/json"}
    if test_name in {"C", "D", "E"}:
        config["response_json_schema"] = SYLLABUS_SCHEMA
    if test_name == "D":
        # The SDK enum is checked at runtime; no hard-coded undocumented values.
        allowed = getattr(types.ThinkingLevel, "__members__", {})
        low = next((v for k, v in allowed.items() if k.casefold() == "low"), None)
        if low is None:
            raise RuntimeError(
                "Installed google-genai SDK does not expose a LOW thinking level; "
                f"available values: {', '.join(allowed)}"
            )
        config["thinking_config"] = types.ThinkingConfig(thinking_level=low)
        config["max_output_tokens"] = 8192
    return types.GenerateContentConfig(**config)


def _client(api_key):
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(
            timeout=30_000,
            retry_options=types.HttpRetryOptions(attempts=1),
        ),
    )


def list_models():
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("GEMINI_API_KEY is not set in backend/.env.", file=sys.stderr)
        return 2
    client = _client(api_key)
    try:
        for model in client.models.list(config=types.ListModelsConfig(page_size=1000)):
            actions = getattr(model, "supported_actions", None) or []
            if "generateContent" in actions and getattr(model, "name", None):
                print(model.name)
        return 0
    except Exception as error:
        print(f"Model listing failed: {type(error).__name__} HTTP {_status_code(error)}", file=sys.stderr)
        return 1
    finally:
        client.close()


def run_test(test_name, model):
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("Probe: GEMINI_API_KEY is not set in backend/.env; no request sent.")
        return 2
    if not model:
        print("Probe: provide --model or set GEMINI_MODEL in backend/.env; no request sent.")
        return 2

    if test_name == "A":
        prompt = "Reply with OK"
        request_model = model
    else:
        prompt = syllabus_prompt("Computer Science", DUMMY_SYLLABUS)
        request_model = model

    try:
        config = _request_config(test_name)
    except Exception as error:
        print(f"Test {test_name}: elapsed_seconds=0.00 exception_type={type(error).__name__} http_status=None finish_reason=None usage_metadata=None")
        return 2

    # SDK retry attempts=1 means a single wire attempt, with no SDK retries.
    client = _client(api_key)
    started = time.monotonic()
    try:
        response = client.models.generate_content(
            model=request_model,
            contents=prompt,
            **({} if config is None else {"config": config}),
        )
        candidates = getattr(response, "candidates", None) or []
        finish_reason = getattr(candidates[0], "finish_reason", None) if candidates else None
        usage = getattr(response, "usage_metadata", None)
        usage_data = {
            "prompt_tokens": _usage_value(usage, "prompt_token_count"),
            "output_tokens": _usage_value(usage, "candidates_token_count"),
            "thinking_tokens": _usage_value(usage, "thoughts_token_count"),
        }
        print(
            f"Test {test_name}: elapsed_seconds={time.monotonic() - started:.2f} "
            f"exception_type=None http_status=None finish_reason={finish_reason} "
            f"usage_metadata={usage_data}"
        )
        return 0
    except Exception as error:
        print(
            f"Test {test_name}: elapsed_seconds={time.monotonic() - started:.2f} "
            f"exception_type={type(error).__name__} http_status={_status_code(error)} "
            "finish_reason=None usage_metadata=None"
        )
        return 1
    finally:
        client.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--test", choices=TEST_NAMES, default="A")
    mode.add_argument("--list-models", action="store_true")
    parser.add_argument("--model", default=os.environ.get("GEMINI_MODEL", "").strip())
    args = parser.parse_args()

    if args.list_models:
        return list_models()
    return run_test(args.test, args.model)


if __name__ == "__main__":
    raise SystemExit(main())
