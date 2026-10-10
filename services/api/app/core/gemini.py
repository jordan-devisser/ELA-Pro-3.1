"""
The purpose of this file is to send one piece of student writing to Gemini and get back a validated grade.

The only function the rest of the backend needs is request_grade(). It takes two pieces of text:

- system_prompt: our instructions to Gemini (who it is, the band descriptors, the rules for feedback)
- user_prompt: the material to grade (the task question, any example essays, and the student's writing)

These are sent separately on purpose. Gemini treats the system prompt as instructions and the user prompt as content, so
anything a student types into their essay is treated as writing to be graded, not as an instruction to follow.

Each call is independent. Gemini is given no memory of earlier essays, so one student's writing can never influence
another student's grade.

Gemini is forced to reply in the JSON shape defined by GeminiGrade (see app/schemas/grading.py). The reply is validated
against that shape before it is returned, so callers either get a complete GeminiGrade or a GeminiError.

GeminiError carries a `retryable` flag so the caller can decide what to do next:

- retryable=True: a temporary problem (Gemini busy, rate limited, timed out, or sent an unusable reply). Trying again later may work.
- retryable=False: a problem that will not fix itself (bad API key, unknown model name, rejected request). Trying again is pointless.
"""

from functools import lru_cache

import httpx
from google import genai
from google.genai import errors, types
from pydantic import ValidationError

from app.core.settings import get_settings
from app.schemas.grading import GeminiGrade

# HTTP status codes from Gemini that mean "temporary problem, try again later"
RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}

class GeminiError(Exception):
    def __init__(self, message: str, retryable: bool):
        super().__init__(message)
        self.retryable = retryable

@lru_cache
def get_gemini_client() -> genai.Client:
    settings = get_settings()

    # The SDK expects its timeout in milliseconds
    return genai.Client(
        api_key=settings.gemini_api_key,
        http_options=types.HttpOptions(timeout=settings.gemini_timeout_secs * 1000)
    )

def request_grade(system_prompt: str, user_prompt: str) -> GeminiGrade:
    settings = get_settings()
    client = get_gemini_client()

    try:
        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_json_schema=GeminiGrade.model_json_schema()
            )
        )
    except errors.APIError as exc:
        # Gemini answered, but with an error status (e.g. 429 rate limited, 503 overloaded, 400 bad request)
        raise GeminiError(
            f"Gemini API error {exc.code}: {exc.message}",
            retryable=exc.code in RETRYABLE_STATUS_CODES
        ) from exc
    except httpx.HTTPError as exc:
        # Gemini never answered (e.g. timed out or the connection dropped)
        raise GeminiError(
            f"Could not reach Gemini: {type(exc).__name__}",
            retryable=True
        ) from exc

    # An empty reply usually means Gemini stopped early (e.g. a safety block, or it ran out of output tokens)
    if not response.text:
        raise GeminiError(
            f"Gemini returned no text (finish reason: {_get_finish_reason(response)})",
            retryable=True
        )

    try:
        return GeminiGrade.model_validate_json(response.text)
    except ValidationError as exc:
        raise GeminiError(
            f"Gemini returned a grade that failed validation: {_describe_first_error(exc)}",
            retryable=True
        ) from exc

def _get_finish_reason(response: types.GenerateContentResponse) -> str:
    if not response.candidates:
        return "no candidates"
    return str(response.candidates[0].finish_reason)

def _describe_first_error(exc: ValidationError) -> str:
    # Name the field and the problem only. The rejected value is left out so student writing never ends up in error logs.
    first_error = exc.errors()[0]
    location = ".".join(str(part) for part in first_error["loc"]) or "reply"
    return f"{location}: {first_error['msg']} ({exc.error_count()} error(s) in total)"