import json
from types import SimpleNamespace

import httpx
import pytest
from google.genai import errors

import app.core.gemini as gemini
from app.schemas.grading import GeminiGrade

CRITERIA_FIELDS = ["task_response", "coherence_cohesion", "lexical_resource", "grammatical_range_accuracy"]

def build_grade(band=6, annotation_count=1, quote="Overall, it is") -> dict:
    criterion = {
        "annotations": [{"quote": quote, "feedback": "Develop this point with an example."}] * annotation_count,
        "comment": "You organise your ideas clearly.",
        "band": band
    }
    return {
        "criteria": {field: criterion for field in CRITERIA_FIELDS},
        "feedback_summary": "You address all parts of the task."
    }

def build_response(text):
    return SimpleNamespace(text=text, candidates=[SimpleNamespace(finish_reason="STOP")])

@pytest.fixture
def gemini_settings():
    return SimpleNamespace(
        gemini_api_key="test-gemini-api-key",
        gemini_model="test-gemini-model",
        gemini_timeout_secs=60
    )

@pytest.fixture
def generate_content(mocker, gemini_settings):
    mocker.patch("app.core.gemini.get_settings", return_value=gemini_settings)

    get_gemini_client = mocker.patch("app.core.gemini.get_gemini_client")
    generate_content = get_gemini_client.return_value.models.generate_content
    generate_content.return_value = build_response(json.dumps(build_grade()))

    return generate_content

def test_request_grade_returns_validated_grade(generate_content):
    result = gemini.request_grade("system prompt", "user prompt")

    assert isinstance(result, GeminiGrade)
    assert result.criteria.task_response.band == 6
    assert result.criteria.task_response.annotations[0].quote == "Overall, it is"
    assert result.feedback_summary == "You address all parts of the task."

def test_request_grade_sends_prompts_separately_and_requests_json(generate_content, gemini_settings):
    gemini.request_grade("system prompt", "user prompt")

    kwargs = generate_content.call_args.kwargs
    assert kwargs["model"] == gemini_settings.gemini_model
    assert kwargs["contents"] == "user prompt"
    assert kwargs["config"].system_instruction == "system prompt"
    assert kwargs["config"].response_mime_type == "application/json"
    assert kwargs["config"].response_json_schema == GeminiGrade.model_json_schema()

@pytest.mark.parametrize("band", [0, 4, 7, 9])
def test_request_grade_accepts_valid_bands(generate_content, band):
    generate_content.return_value = build_response(json.dumps(build_grade(band=band)))

    result = gemini.request_grade("system prompt", "user prompt")

    assert result.criteria.lexical_resource.band == band

@pytest.mark.parametrize(
    "reply",
    [
        "Sure! Here is the grade",
        json.dumps({"feedback_summary": "Missing the criteria."}),
        json.dumps(build_grade(band=6.3)),
        json.dumps(build_grade(band=6.5)),
        json.dumps(build_grade(band=10)),
        json.dumps(build_grade(annotation_count=6)),
        json.dumps(build_grade(quote="   "))
    ]
)
def test_request_grade_raises_retryable_error_for_invalid_reply(generate_content, reply):
    generate_content.return_value = build_response(reply)

    with pytest.raises(gemini.GeminiError) as exc_info:
        gemini.request_grade("system prompt", "user prompt")

    assert exc_info.value.retryable is True

def test_request_grade_error_does_not_include_rejected_value(generate_content):
    generate_content.return_value = build_response(json.dumps(build_grade(band=6.3)))

    with pytest.raises(gemini.GeminiError) as exc_info:
        gemini.request_grade("system prompt", "user prompt")

    assert "criteria.task_response.band" in str(exc_info.value)
    assert "6.3" not in str(exc_info.value)

def test_request_grade_raises_retryable_error_for_empty_reply(generate_content):
    generate_content.return_value = SimpleNamespace(text=None, candidates=None)

    with pytest.raises(gemini.GeminiError) as exc_info:
        gemini.request_grade("system prompt", "user prompt")

    assert exc_info.value.retryable is True
    assert "no candidates" in str(exc_info.value)

@pytest.mark.parametrize(
    ("status_code", "expected_retryable"),
    [(429, True), (500, True), (503, True), (400, False), (403, False), (404, False)]
)
def test_request_grade_flags_which_api_errors_are_retryable(generate_content, status_code, expected_retryable):
    generate_content.side_effect = errors.APIError(status_code, {"error": {"message": "Gemini said no"}})

    with pytest.raises(gemini.GeminiError) as exc_info:
        gemini.request_grade("system prompt", "user prompt")

    assert exc_info.value.retryable is expected_retryable
    assert str(status_code) in str(exc_info.value)

def test_request_grade_raises_retryable_error_for_timeout(generate_content):
    generate_content.side_effect = httpx.ReadTimeout("timed out")

    with pytest.raises(gemini.GeminiError) as exc_info:
        gemini.request_grade("system prompt", "user prompt")

    assert exc_info.value.retryable is True