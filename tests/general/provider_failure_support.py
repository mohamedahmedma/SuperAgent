# -*- coding: utf-8 -*-
"""Real provider failures, built the way the OpenAI client builds them.

A stand-in is how the grader's retry passed its tests while it could not run: the tests
raised a fake `LengthFinishReasonError`, and the provider in production never raises the
real one — it reports a cut-off as an HTTP 400. Everything here is the client's own
exception class, carrying a body in the shape a provider actually sent, so a test that
passes on these passes on what production receives.
"""

import httpx
import openai
from openai.types.chat import ChatCompletion

URL = "https://provider.invalid/v1/chat/completions"

#: Verbatim from a live turn (2026-12-23, Groq, `openai/gpt-oss-20b`, strict
#: json_schema): the whole grade, minus its final `}`. The turn told the parent the
#: knowledge base had a technical problem.
LIVE_FAILED_GENERATION = (
    '{"relevance":"strong","answerability":"sufficient","ambiguity":"none",'
    '"constraints_discriminate":"unknown","route":"answer","confidence":0.95,'
    '"missing_slots":[],"hitl_prompt":"","hitl_options":[],'
    '"reason":"The retrieved snippets contain detailed fee tables and payment schedules '
    "for the school, directly addressing the user’s request for the school’s "
    'fees.","supporting_chunks":[1,3]'
)

#: Groq's message on every `json_validate_failed`.
GROQ_JSON_FAILED_MESSAGE = (
    "Failed to generate JSON. Please adjust your prompt. See 'failed_generation' for more details."
)

#: What Groq puts in `failed_generation` when the output ceiling ended the call — measured
#: on the same model with `max_completion_tokens=120`.
GROQ_CUT_OFF = "max completion tokens reached before generating a valid document"

#: The class the client raises for each status (openai `_make_status_error`).
_STATUS_CLASSES = {
    400: openai.BadRequestError,
    401: openai.AuthenticationError,
    403: openai.PermissionDeniedError,
    404: openai.NotFoundError,
    409: openai.ConflictError,
    422: openai.UnprocessableEntityError,
    429: openai.RateLimitError,
}


def status_error(status: int, error: dict, *, cls=None, request_id: str = "req_test"):
    """An `APIStatusError` as the client raises it for `status` and this error body.

    The client hands the exception the INNER error object as `body` and puts the whole
    response body in its message, so both are reproduced.
    """
    request = httpx.Request("POST", URL)
    response = httpx.Response(
        status, request=request, json={"error": error}, headers={"x-request-id": request_id}
    )
    if cls is None:
        cls = (
            openai.InternalServerError
            if status >= 500
            else _STATUS_CLASSES.get(status, openai.APIStatusError)
        )
    return cls(f"Error code: {status} - {{'error': {error!r}}}", response=response, body=error)


def text_status_error(status: int, text: str):
    """A status error whose body is not JSON: the client keeps the raw text as both the
    message and the body."""
    request = httpx.Request("POST", URL)
    response = httpx.Response(status, request=request, text=text)
    cls = _STATUS_CLASSES.get(status, openai.APIStatusError)
    return cls(text, response=response, body=text)


def groq_json_failed(failed_generation: str):
    """Groq's HTTP 400 for a structured output it would not accept."""
    return status_error(
        400,
        {
            "message": GROQ_JSON_FAILED_MESSAGE,
            "type": "invalid_request_error",
            "code": "json_validate_failed",
            "failed_generation": failed_generation,
        },
    )


def completion(content, finish_reason: str = "stop") -> ChatCompletion:
    return ChatCompletion.model_validate(
        {
            "id": "chatcmpl-test",
            "object": "chat.completion",
            "created": 0,
            "model": "test-model",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": finish_reason,
                    "message": {"role": "assistant", "content": content},
                }
            ],
        }
    )


def length_error(content=None):
    """What the client raises for a 200 that stopped at `finish_reason: length`."""
    return openai.LengthFinishReasonError(completion=completion(content, "length"))


def ok_response(content: str) -> httpx.Response:
    """The HTTP response of a 200 whose content the client could not use — what
    LangChain attaches to the exception as `.response`."""
    request = httpx.Request("POST", URL)
    return httpx.Response(200, request=request, json=completion(content).model_dump())
