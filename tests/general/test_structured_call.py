# -*- coding: utf-8 -*-
"""A structured call survives what providers do to its answer — whichever provider.

The failure this exists for (2026-12-23): Groq returned HTTP 400 `json_validate_failed`
for a grade that was complete except for its final `}`, and the parent was told the
knowledge base had a technical problem. The retry written for a cut-off grade could not
help either: it waited for `LengthFinishReasonError`, and Groq reports a cut-off as a 400.

So these pin behaviour, not one provider's wording:

  * an object the model finished writing is used, whatever refused it — and an object it
    did NOT finish is never completed from defaults or guesses;
  * every failure is read by what it is — cut off, unusable, refused, impossible,
    transient — from the client's own exception types and body shapes;
  * only a failure about the OUTPUT is asked for again, once; transport failures are the
    provider client's to retry, and everything else is raised as it came.
"""

import json
import unittest

import httpx
import openai
from langchain_core.exceptions import OutputParserException
from pydantic import BaseModel, ValidationError

from backend.agent.rag.pipeline import EvidenceGrade
from backend.structured_call import (
    FailureKind,
    ProviderFailure,
    RejectedOutputReader,
    StructuredCall,
)
from tests.general.provider_failure_support import (
    GROQ_CUT_OFF,
    GROQ_JSON_FAILED_MESSAGE,
    LIVE_FAILED_GENERATION,
    URL,
    groq_json_failed,
    length_error,
    ok_response,
    status_error,
)

COMPLETE_GRADE = LIVE_FAILED_GENERATION + "}"


class _Scored(BaseModel):
    label: str
    score: float


class _Inner(BaseModel):
    a: str


class _Outer(BaseModel):
    tag: str
    inner: _Inner


def _parse_error(text: str, schema=EvidenceGrade) -> ValidationError:
    try:
        schema.model_validate_json(text)
    except ValidationError as error:
        return error
    raise AssertionError("expected the text not to parse")


class ARefusedOutputIsUsedOnlyWhenTheModelFinishedIt(unittest.TestCase):
    def setUp(self):
        self.reader = RejectedOutputReader(EvidenceGrade)

    def test_the_live_failure_is_the_whole_grade_minus_its_closing_brace(self):
        recovery = self.reader.read([LIVE_FAILED_GENERATION])

        self.assertEqual("unclosed", recovery.how)
        grade = recovery.value
        self.assertEqual(
            ("strong", "sufficient", "answer"), (grade.relevance, grade.answerability, grade.route)
        )
        self.assertEqual([1, 3], grade.supporting_chunks)
        self.assertEqual(0.95, grade.confidence)
        self.assertIn("school’s fees", grade.reason)

    def test_a_complete_object_refused_anyway_is_used_as_sent(self):
        """A provider's validator, or a client's parser, can refuse an object the schema
        accepts. The schema decides."""
        recovery = self.reader.read([COMPLETE_GRADE])
        self.assertEqual("as_sent", recovery.how)
        self.assertEqual("answer", recovery.value.route)

    def test_an_object_inside_other_text_is_found(self):
        for wrapped in (
            f"```json\n{COMPLETE_GRADE}\n```",
            f"Here is the grade:\n{COMPLETE_GRADE}",
            f"{COMPLETE_GRADE}<|end|>",
        ):
            with self.subTest(wrapped=wrapped[:12]):
                recovery = self.reader.read([wrapped])
                self.assertEqual("embedded", recovery.how)
                self.assertEqual([1, 3], recovery.value.supporting_chunks)

    def test_a_string_cut_short_is_never_completed(self):
        """Closing the quote would invent where the reason ended — and on a clarify, the
        cut string would be the question shown to the parent."""
        cut = LIVE_FAILED_GENERATION[: LIVE_FAILED_GENERATION.index("detailed")]
        self.assertIsNone(self.reader.read([cut]))

    def test_a_list_cut_short_is_never_closed(self):
        """`[1,3` may have been `[1,3,5]`: closing it would drop a chunk the grader cited."""
        cut = LIVE_FAILED_GENERATION[: -len("]")]
        self.assertTrue(cut.endswith("[1,3"))
        self.assertIsNone(self.reader.read([cut]))

    def test_a_number_at_the_cut_is_not_trusted(self):
        """`0.9` may be the first half of `0.95`, and nothing in the text can tell."""
        reader = RejectedOutputReader(_Scored)
        self.assertIsNone(reader.read(['{"label":"a","score":0.9']))
        self.assertEqual(0.9, reader.read(['{"label":"a","score":0.9}']).value.score)

    def test_a_field_the_model_never_wrote_is_not_filled_from_its_default(self):
        """`supporting_chunks` defaults to [] — "every snippet contributes". Letting the
        default stand in for a judgement the model never made is a fabricated grade."""
        grade = json.loads(COMPLETE_GRADE)
        del grade["supporting_chunks"]
        self.assertIsNone(self.reader.read([json.dumps(grade)]))

    def test_the_schema_is_the_arbiter_not_the_provider(self):
        grade = json.loads(COMPLETE_GRADE)
        grade["route"] = "maybe"
        self.assertIsNone(self.reader.read([json.dumps(grade)]))

    def test_only_the_outer_object_is_ever_closed(self):
        """An unclosed inner object may have had more fields to come."""
        reader = RejectedOutputReader(_Outer)
        self.assertIsNone(reader.read(['{"tag":"x","inner":{"a":"b"']))
        recovery = reader.read(['{"tag":"x","inner":{"a":"b"}'])
        self.assertEqual(("unclosed", "b"), (recovery.how, recovery.value.inner.a))

    def test_a_providers_sentence_is_not_an_object(self):
        for text in (GROQ_CUT_OFF, "", "   ", "{", "[1, 3]"):
            with self.subTest(text=text):
                self.assertIsNone(self.reader.read([text]))

    def test_the_first_text_that_holds_the_object_wins(self):
        recovery = self.reader.read([GROQ_CUT_OFF, '{"relevance":', LIVE_FAILED_GENERATION])
        self.assertEqual("answer", recovery.value.route)


class EveryProviderFailureIsReadByWhatItIs(unittest.TestCase):
    def test_groq_refusing_the_live_grade_is_a_malformed_output_carrying_its_text(self):
        failure = ProviderFailure.of(groq_json_failed(LIVE_FAILED_GENERATION))

        self.assertEqual(FailureKind.MALFORMED, failure.kind)
        self.assertEqual((LIVE_FAILED_GENERATION,), failure.generations)
        self.assertEqual(
            (400, "json_validate_failed", "req_test"),
            (failure.status, failure.code, failure.request_id),
        )

    def test_groq_reporting_a_cut_off_as_a_400_is_a_truncation(self):
        """The case the old retry could never see: same status and code as a malformed
        grade, told apart only by the sentence Groq writes where the output would be."""
        failure = ProviderFailure.of(groq_json_failed(GROQ_CUT_OFF))

        self.assertEqual(FailureKind.TRUNCATED, failure.kind)
        self.assertEqual((), failure.generations)

    def test_a_200_stopped_at_the_ceiling_is_a_truncation_carrying_what_was_written(self):
        self.assertEqual(FailureKind.TRUNCATED, ProviderFailure.of(length_error()).kind)
        failure = ProviderFailure.of(length_error('{"relevance":"strong"'))
        self.assertEqual(FailureKind.TRUNCATED, failure.kind)
        self.assertEqual(('{"relevance":"strong"',), failure.generations)

    def test_a_200_the_client_could_not_parse_is_malformed(self):
        """The same missing brace from a provider that does not validate: the OpenAI
        client's own parse raises pydantic's error, with the text as its input."""
        failure = ProviderFailure.of(_parse_error(LIVE_FAILED_GENERATION))

        self.assertEqual(FailureKind.MALFORMED, failure.kind)
        self.assertIn(LIVE_FAILED_GENERATION, failure.generations)

    def test_the_response_langchain_attaches_is_read_for_the_model_text(self):
        """A schema mismatch names fields, not the text. LangChain attaches the raw
        response to anything raised while parsing, and the text is in there."""
        error = _parse_error('{"relevance": "strong"}')
        error.response = ok_response(LIVE_FAILED_GENERATION)

        failure = ProviderFailure.of(error)
        self.assertEqual(FailureKind.MALFORMED, failure.kind)
        self.assertIn(LIVE_FAILED_GENERATION, failure.generations)

    def test_langchains_own_parser_failure_is_malformed(self):
        failure = ProviderFailure.of(
            OutputParserException("bad", llm_output=LIVE_FAILED_GENERATION)
        )
        self.assertEqual(FailureKind.MALFORMED, failure.kind)
        self.assertEqual((LIVE_FAILED_GENERATION,), failure.generations)

    def test_a_gateway_relaying_the_upstream_error_as_a_string_is_unwrapped(self):
        upstream = {
            "error": {
                "message": GROQ_JSON_FAILED_MESSAGE,
                "code": "json_validate_failed",
                "failed_generation": LIVE_FAILED_GENERATION,
            }
        }
        error = status_error(
            400,
            {
                "message": "Provider returned error",
                "code": 400,
                "metadata": {"raw": json.dumps(upstream), "provider_name": "Upstream"},
            },
        )

        failure = ProviderFailure.of(error)
        self.assertEqual(FailureKind.MALFORMED, failure.kind)
        self.assertIn(LIVE_FAILED_GENERATION, failure.generations)

    def test_the_model_text_never_classifies_its_own_failure(self):
        """A reason that happens to say "not supported" or "context window" is the
        model talking about the snippets, not the provider refusing the request."""
        generation = (
            '{"relevance":"weak","reason":"fees for this year are not supported by the '
            'context window of these snippets"'
        )
        self.assertEqual(
            FailureKind.MALFORMED, ProviderFailure.of(groq_json_failed(generation)).kind
        )

    def test_a_prompt_longer_than_the_context_is_rejected_not_truncated(self):
        """More output room makes this one worse, so it must never reach the retry."""
        from langchain_openai.chat_models.base import OpenAIContextOverflowError

        overflow = status_error(
            400,
            {"message": "This model's maximum context length is 8192 tokens.", "code": None},
            cls=OpenAIContextOverflowError,
        )
        worded = status_error(
            400,
            {
                "message": "This model's maximum context length is 8192 tokens. However, you "
                "requested 9000 tokens. Please reduce the length of the messages.",
                "code": "context_length_exceeded",
            },
        )
        for error in (overflow, worded):
            with self.subTest(error=type(error).__name__):
                self.assertEqual(FailureKind.REJECTED, ProviderFailure.of(error).kind)

    def test_asking_for_more_tokens_than_a_model_allows_is_not_a_cut_off(self):
        for message in (
            "max_tokens must be at most 8192, got 100000",
            "max_tokens (100000) exceeds the maximum allowed (8192)",
        ):
            with self.subTest(message=message):
                error = status_error(400, {"message": message, "code": "invalid_value"})
                self.assertEqual(FailureKind.REJECTED, ProviderFailure.of(error).kind)

    def test_an_unsupported_response_format_is_rejected(self):
        """It mentions json and schema, and is still the request, not the output."""
        error = status_error(
            400,
            {
                "message": "'response_format' of type 'json_schema' is not supported with this model",
                "code": None,
            },
        )
        self.assertEqual(FailureKind.REJECTED, ProviderFailure.of(error).kind)

    def test_requests_that_cannot_succeed_are_rejected(self):
        cases = {
            "401": status_error(401, {"message": "Invalid API Key", "code": "invalid_api_key"}),
            "403": status_error(403, {"message": "Forbidden", "code": None}),
            "404": status_error(404, {"message": "The model does not exist", "code": None}),
            "409": status_error(409, {"message": "Conflict", "code": None}),
            "413": status_error(413, {"message": "Request too large", "code": None}),
            # Together, when a model stopped being served: a 400 that no retry can change.
            "model_not_available": status_error(
                400,
                {
                    "message": "Unable to access model openai/gpt-oss-20b",
                    "code": "model_not_available",
                },
            ),
        }
        for name, error in cases.items():
            with self.subTest(name):
                self.assertEqual(FailureKind.REJECTED, ProviderFailure.of(error).kind)

    def test_transport_and_capacity_failures_are_transient(self):
        request = httpx.Request("POST", URL)
        cases = {
            "408": status_error(408, {"message": "Request timeout", "code": None}),
            "429": status_error(
                429, {"message": "Rate limit reached", "code": "rate_limit_exceeded"}
            ),
            "500": status_error(500, {"message": "Internal error", "code": None}),
            "503": status_error(503, {"message": "Service unavailable", "code": None}),
            "timeout": openai.APITimeoutError(request=request),
            "connection": openai.APIConnectionError(request=request),
        }
        for name, error in cases.items():
            with self.subTest(name):
                self.assertEqual(FailureKind.TRANSIENT, ProviderFailure.of(error).kind)

    def test_a_refusal_is_refused(self):
        from langchain_openai.chat_models.base import OpenAIRefusalError

        for error in (openai.ContentFilterFinishReasonError(), OpenAIRefusalError("no")):
            with self.subTest(error=type(error).__name__):
                self.assertEqual(FailureKind.REFUSED, ProviderFailure.of(error).kind)

    def test_an_error_this_module_does_not_know_is_unknown(self):
        for error in (RuntimeError("bug"), KeyError("x"), AttributeError("y")):
            with self.subTest(error=type(error).__name__):
                self.assertEqual(FailureKind.UNKNOWN, ProviderFailure.of(error).kind)

    def test_a_wrapper_is_read_through_to_its_cause(self):
        try:
            try:
                raise groq_json_failed(LIVE_FAILED_GENERATION)
            except openai.BadRequestError as cause:
                raise RuntimeError("the call failed") from cause
        except RuntimeError as wrapped:
            failure = ProviderFailure.of(wrapped)

        self.assertEqual(FailureKind.MALFORMED, failure.kind)
        self.assertIn(LIVE_FAILED_GENERATION, failure.generations)

    def test_a_suppressed_context_is_not_followed(self):
        try:
            try:
                raise groq_json_failed(LIVE_FAILED_GENERATION)
            except openai.BadRequestError:
                raise RuntimeError("unrelated") from None
        except RuntimeError as error:
            self.assertEqual(FailureKind.UNKNOWN, ProviderFailure.of(error).kind)

    def test_only_output_failures_are_worth_asking_again(self):
        self.assertEqual(
            {FailureKind.TRUNCATED, FailureKind.MALFORMED},
            {kind for kind in FailureKind if kind.retryable},
        )


class _Model:
    def __init__(self, *outcomes):
        self._outcomes = list(outcomes)
        self.calls = 0

    def with_structured_output(self, _schema):
        return self

    def invoke(self, _messages):
        self.calls += 1
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class _RetryModel:
    """Builds the retry model on demand, and counts how often it was asked to."""

    def __init__(self, model=None, *, fails=False):
        self.model = model
        self.fails = fails
        self.built = 0

    def __call__(self):
        self.built += 1
        if self.fails:
            raise RuntimeError("the retry model cannot be built")
        return self.model


_GRADE = EvidenceGrade(
    relevance="strong", answerability="sufficient", route="answer", confidence=0.9
)
_UNSALVAGEABLE = '{"relevance":"strong","answerability":'


def _call(retry=None) -> StructuredCall:
    return StructuredCall(EvidenceGrade, purpose="test grading", retry_model=retry)


class OneCallSurvivesWhatTheProviderDoes(unittest.TestCase):
    def test_a_grade_that_arrives_whole_is_used_and_nothing_else_is_built(self):
        model, retry = _Model(_GRADE), _RetryModel(_Model(_GRADE))
        result = _call(retry).invoke(model, [])

        self.assertIs(_GRADE, result.value)
        self.assertEqual((1, (), 1, 0), (result.attempts, result.notes, model.calls, retry.built))

    def test_the_live_failure_is_answered_from_its_own_text_without_a_second_call(self):
        model, retry = _Model(groq_json_failed(LIVE_FAILED_GENERATION)), _RetryModel(_Model(_GRADE))
        result = _call(retry).invoke(model, [])

        self.assertEqual(("answer", [1, 3]), (result.value.route, result.value.supporting_chunks))
        self.assertEqual((1, 1, 0), (result.attempts, model.calls, retry.built))
        self.assertEqual(
            ("test grading recovered from a malformed response (closing brace restored)",),
            result.notes,
        )

    def test_a_cut_off_is_asked_for_once_more_with_the_retry_model(self):
        for name, cut_off in (
            ("400 saying so", groq_json_failed(GROQ_CUT_OFF)),
            ("200 at finish_reason length", length_error()),
        ):
            with self.subTest(name):
                retry = _RetryModel(_Model(_GRADE))
                result = _call(retry).invoke(_Model(cut_off), [])

                self.assertIs(_GRADE, result.value)
                self.assertEqual((2, 1, 1), (result.attempts, retry.built, retry.model.calls))
                self.assertEqual(
                    ("test grading retried once after a truncated response",), result.notes
                )

    def test_an_unusable_grade_with_nothing_to_salvage_is_asked_for_once_more(self):
        retry = _RetryModel(_Model(_GRADE))
        result = _call(retry).invoke(_Model(groq_json_failed(_UNSALVAGEABLE)), [])

        self.assertIs(_GRADE, result.value)
        self.assertEqual(("test grading retried once after a malformed response",), result.notes)

    def test_a_second_failure_is_raised_and_no_third_call_is_made(self):
        second = groq_json_failed(_UNSALVAGEABLE)
        retry = _RetryModel(_Model(second))
        with self.assertRaises(openai.BadRequestError) as raised:
            _call(retry).invoke(_Model(length_error()), [])

        self.assertIs(second, raised.exception)
        self.assertEqual(1, retry.model.calls)

    def test_a_second_failure_that_carries_the_object_is_used(self):
        retry = _RetryModel(_Model(groq_json_failed(LIVE_FAILED_GENERATION)))
        result = _call(retry).invoke(_Model(groq_json_failed(GROQ_CUT_OFF)), [])

        self.assertEqual("answer", result.value.route)
        self.assertEqual(2, result.attempts)
        self.assertEqual(
            (
                "test grading retried once after a truncated response",
                "test grading recovered from a malformed response (closing brace restored)",
            ),
            result.notes,
        )

    def test_failures_a_retry_cannot_fix_are_raised_without_one(self):
        """Transport failures were already retried by the provider client; asking again
        here would multiply its retries. The rest would send the same request into the
        same refusal."""
        for name, error in {
            "auth": status_error(401, {"message": "Invalid API Key", "code": "invalid_api_key"}),
            "rate limit": status_error(429, {"message": "Rate limit reached", "code": None}),
            "server": status_error(503, {"message": "Service unavailable", "code": None}),
            "content filter": openai.ContentFilterFinishReasonError(),
            "a bug": RuntimeError("bug"),
        }.items():
            with self.subTest(name):
                model, retry = _Model(error), _RetryModel(_Model(_GRADE))
                with self.assertRaises(type(error)) as raised:
                    _call(retry).invoke(model, [])
                self.assertIs(error, raised.exception)
                self.assertEqual((1, 0), (model.calls, retry.built))

    def test_without_a_retry_model_an_output_failure_is_raised_as_it_came(self):
        error = groq_json_failed(_UNSALVAGEABLE)
        with self.assertRaises(openai.BadRequestError) as raised:
            _call(None).invoke(_Model(error), [])
        self.assertIs(error, raised.exception)

    def test_a_retry_model_that_cannot_be_had_leaves_the_providers_failure_standing(self):
        for retry in (_RetryModel(fails=True), _RetryModel(None)):
            with self.subTest(fails=retry.fails):
                error = length_error()
                with self.assertRaises(openai.LengthFinishReasonError) as raised:
                    _call(retry).invoke(_Model(error), [])
                self.assertIs(error, raised.exception)
                self.assertEqual(1, retry.built)

    def test_each_failure_is_logged_with_what_the_provider_called_it(self):
        """The log line is how a recurrence gets counted: the kind, the provider's code,
        its request id, and how the model's text ended."""
        with self.assertLogs("backend.structured_call", "WARNING") as logs:
            _call(_RetryModel(_Model(_GRADE))).invoke(_Model(groq_json_failed(GROQ_CUT_OFF)), [])

        line = "\n".join(logs.output)
        for expected in (
            "truncated",
            "status=400",
            "code=json_validate_failed",
            "request_id=req_test",
        ):
            self.assertIn(expected, line)


if __name__ == "__main__":
    unittest.main()
