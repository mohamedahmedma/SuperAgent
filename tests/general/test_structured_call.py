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
import logging
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

import httpx
import openai
from langchain_core.exceptions import OutputParserException
from openai.types.chat import ChatCompletion
from pydantic import BaseModel, Field, ValidationError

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
    completion,
    groq_json_failed,
    length_error,
    ok_response,
    status_error,
    text_status_error,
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


class NoCutOfTheGradeIsEverMistakenForTheGrade(unittest.TestCase):
    """The reader's whole promise, swept rather than sampled: wherever a provider stops
    the live grade, what comes back is either nothing or exactly what the model wrote."""

    def setUp(self):
        self.reader = RejectedOutputReader(EvidenceGrade)
        self.whole = EvidenceGrade.model_validate_json(COMPLETE_GRADE)

    def test_every_prefix_reads_as_nothing_or_as_the_whole_grade(self):
        recovered_at = []
        for cut in range(len(COMPLETE_GRADE) + 1):
            recovery = self.reader.read([COMPLETE_GRADE[:cut]])
            if recovery is None:
                continue
            self.assertEqual(self.whole, recovery.value, f"cut at {cut}")
            recovered_at.append((cut, recovery.how))

        # Only two prefixes hold the grade: the whole text, and the whole text but for
        # its closing brace. No earlier cut is ever "repaired" into a grade.
        self.assertEqual(
            [(len(COMPLETE_GRADE) - 1, "unclosed"), (len(COMPLETE_GRADE), "as_sent")],
            recovered_at,
        )

    def test_every_prefix_of_a_grade_whose_last_field_is_text_is_nothing_until_it_closes(self):
        """The same sweep with a string as the last value: a cut inside it must never
        close the quote — on a clarify, that string is the question shown to the parent."""
        grade = json.loads(COMPLETE_GRADE)
        grade["route"], grade["hitl_prompt"] = "clarify", "Which year do you mean, 2025 or 2026?"
        ordered = {k: v for k, v in grade.items() if k != "hitl_prompt"}
        ordered["hitl_prompt"] = grade["hitl_prompt"]
        text = json.dumps(ordered, ensure_ascii=False, separators=(",", ":"))

        for cut in range(len(text) - 1):
            self.assertIsNone(self.reader.read([text[:cut]]), f"cut at {cut}")
        self.assertEqual(
            "Which year do you mean, 2025 or 2026?",
            self.reader.read([text[:-1]]).value.hitl_prompt,
        )

    def test_whitespace_before_the_missing_brace_does_not_matter(self):
        for tail in ("\n", "  ", "\r\n\t"):
            with self.subTest(tail=repr(tail)):
                recovery = self.reader.read([LIVE_FAILED_GENERATION + tail])
                self.assertEqual(("unclosed", self.whole), (recovery.how, recovery.value))

    def test_a_byte_order_mark_before_the_object_does_not_hide_it(self):
        recovery = self.reader.read(["﻿" + COMPLETE_GRADE])
        self.assertEqual(self.whole, recovery.value)

    def test_a_trailing_comma_means_more_was_coming(self):
        self.assertIsNone(self.reader.read([LIVE_FAILED_GENERATION + ","]))
        self.assertIsNone(self.reader.read([LIVE_FAILED_GENERATION + ', "']))

    def test_a_complete_literal_is_trusted_and_a_cut_one_is_not(self):
        class _Flagged(BaseModel):
            label: str
            done: bool

        reader = RejectedOutputReader(_Flagged)
        self.assertTrue(reader.read(['{"label":"a","done":true']).value.done)
        self.assertFalse(reader.read(['{"label":"a","done":false']).value.done)
        for cut in ('{"label":"a","done":tru', '{"label":"a","done":f', '{"label":"a","done":'):
            with self.subTest(cut=cut):
                self.assertIsNone(reader.read([cut]))

    def test_a_cut_number_in_any_notation_is_not_trusted(self):
        reader = RejectedOutputReader(_Scored)
        for cut in ("1", "-", "1.", "1e", "1e5", "-0"):
            with self.subTest(cut=cut):
                self.assertIsNone(reader.read(['{"label":"a","score":' + cut]))

    def test_braces_and_escaped_quotes_inside_the_text_are_the_texts(self):
        grade = json.loads(COMPLETE_GRADE)
        grade["reason"] = 'Table row {"fee": 1200} says "per term" \\ and } closes nothing'
        text = json.dumps(grade, separators=(",", ":"))

        recovery = self.reader.read([text[:-1]])
        self.assertEqual(("unclosed", grade["reason"]), (recovery.how, recovery.value.reason))
        self.assertEqual(grade["reason"], self.reader.read([text]).value.reason)

    def test_text_in_any_script_is_read_as_written(self):
        grade = json.loads(COMPLETE_GRADE)
        grade["reason"] = "المصروفات الدراسية موجودة في الجدول — الفصل الأول والثاني"
        for ensure_ascii in (True, False):
            with self.subTest(ensure_ascii=ensure_ascii):
                text = json.dumps(grade, ensure_ascii=ensure_ascii, separators=(",", ":"))
                self.assertEqual(grade["reason"], self.reader.read([text[:-1]]).value.reason)

    def test_keys_the_schema_does_not_know_are_left_to_the_schema(self):
        """EvidenceGrade ignores unknown keys, so a model that adds one has still
        written every field the schema asked for."""
        grade = json.loads(COMPLETE_GRADE)
        grade["note"] = "extra"
        recovery = self.reader.read([json.dumps(grade)[:-1]])
        self.assertEqual(self.whole, recovery.value)

    def test_values_the_schema_refuses_are_refused_whatever_the_shape(self):
        for field, value in (
            ("confidence", 1.5),
            ("confidence", -0.1),
            ("supporting_chunks", ["one"]),
            ("relevance", None),
            ("missing_slots", "fees"),
        ):
            with self.subTest(field=field, value=value):
                grade = json.loads(COMPLETE_GRADE)
                grade[field] = value
                text = json.dumps(grade)
                self.assertIsNone(self.reader.read([text]))
                self.assertIsNone(self.reader.read([text[:-1]]))

    def test_a_schema_written_by_its_aliases_is_read_by_them(self):
        class _Aliased(BaseModel):
            label: str = Field(alias="Label")
            score: float = Field(alias="Score")

        reader = RejectedOutputReader(_Aliased)
        recovery = reader.read(['{"Label":"a","Score":0.5,"note":"x"'])
        self.assertEqual(("a", 0.5), (recovery.value.label, recovery.value.score))
        self.assertIsNone(reader.read(['{"label":"a","score":0.5}']))

    def test_a_complete_grade_followed_by_anything_is_the_grade(self):
        for suffix in ("}", "\n\nI hope this helps.", "<|eot_id|>{", '{"relevance":'):
            with self.subTest(suffix=suffix):
                recovery = self.reader.read([COMPLETE_GRADE + suffix])
                self.assertEqual(("embedded", self.whole), (recovery.how, recovery.value))

    def test_a_reasoning_model_drafting_before_its_answer_yields_the_answer(self):
        """Draft objects that do not fit the schema are passed over for the one that does."""
        text = 'Draft: {"route": "answer"} — final: ' + COMPLETE_GRADE
        self.assertEqual(self.whole, self.reader.read([text]).value)

    def test_text_that_is_mostly_braces_is_read_quickly_and_gives_nothing(self):
        for text in ("{" * 200_000, '{"a":' * 50_000, "x {" * 100_000):
            with self.subTest(text=text[:10]):
                started = time.perf_counter()
                self.assertIsNone(self.reader.read([text]))
                self.assertLess(time.perf_counter() - started, 2.0)

    def test_an_object_past_the_search_bound_is_not_hunted_for(self):
        """The bound is what keeps a pathological text cheap; it is not a guarantee to
        find an object after dozens of stray braces."""
        noisy = "{ " * (RejectedOutputReader._MAX_STARTS + 1) + COMPLETE_GRADE
        self.assertIsNone(self.reader.read([noisy]))
        within = "{ " * (RejectedOutputReader._MAX_STARTS - 1) + COMPLETE_GRADE
        self.assertEqual(self.whole, self.reader.read([within]).value)

    def test_no_texts_and_empty_texts_give_nothing(self):
        self.assertIsNone(self.reader.read([]))
        self.assertIsNone(self.reader.read(["", None]))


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


def _message(content, **extra) -> dict:
    return {"role": "assistant", "content": content, **extra}


class FailuresInShapesNoProviderPromisedAreStillRead(unittest.TestCase):
    """Bodies that are not JSON, codes without messages, wordings other providers use,
    chains of wrappers — read without a crash and without a guess."""

    def test_a_body_that_is_not_json_is_read_from_the_message(self):
        error = text_status_error(400, "Bad Request")
        failure = ProviderFailure.of(error)

        self.assertEqual((FailureKind.REJECTED, ()), (failure.kind, failure.generations))
        self.assertEqual((400, None, None), (failure.status, failure.code, failure.request_id))
        self.assertEqual("BadRequestError status=400", failure.describe())

    def test_a_gateways_html_error_page_is_transient(self):
        for status in (502, 504):
            with self.subTest(status=status):
                error = text_status_error(status, "<html><body>Bad gateway</body></html>")
                self.assertEqual(FailureKind.TRANSIENT, ProviderFailure.of(error).kind)

    def test_every_5xx_is_transient_whatever_it_says(self):
        for status in (500, 502, 503, 504, 529):
            with self.subTest(status=status):
                error = status_error(
                    status, {"message": "Failed to generate JSON", "code": "json_validate_failed"}
                )
                self.assertEqual(FailureKind.TRANSIENT, ProviderFailure.of(error).kind)

    def test_a_status_error_without_a_body_is_rejected(self):
        request = httpx.Request("POST", URL)
        error = openai.BadRequestError(
            "Error code: 400", response=httpx.Response(400, request=request), body=None
        )
        self.assertEqual(FailureKind.REJECTED, ProviderFailure.of(error).kind)

    def test_a_400_that_says_nothing_about_the_output_is_rejected(self):
        """Not knowing why the request failed is not a reason to send it again."""
        error = status_error(
            400, {"message": "Invalid request", "type": "invalid_request_error", "code": None}
        )
        self.assertEqual(FailureKind.REJECTED, ProviderFailure.of(error).kind)

    def test_a_status_that_decides_is_not_overruled_by_a_generation(self):
        error = status_error(
            401, {"message": "Invalid API Key", "failed_generation": LIVE_FAILED_GENERATION}
        )
        failure = ProviderFailure.of(error)
        self.assertEqual(FailureKind.REJECTED, failure.kind)
        self.assertEqual((LIVE_FAILED_GENERATION,), failure.generations)

    def test_an_unprocessable_output_with_its_generation_is_malformed(self):
        error = status_error(
            422,
            {
                "message": "Output does not match the requested format",
                "failed_generation": LIVE_FAILED_GENERATION,
            },
        )
        failure = ProviderFailure.of(error)
        self.assertEqual(FailureKind.MALFORMED, failure.kind)
        self.assertEqual((LIVE_FAILED_GENERATION,), failure.generations)

    def test_a_refused_output_with_nothing_to_show_is_still_malformed(self):
        failure = ProviderFailure.of(groq_json_failed(""))
        self.assertEqual((FailureKind.MALFORMED, ()), (failure.kind, failure.generations))

    def test_groqs_failed_tool_call_is_malformed_and_carries_the_call(self):
        """With function calling instead of json_schema Groq sends `tool_use_failed`, and
        the generation is the call as the model wrote it, markup included."""
        generation = f"<function=EvidenceGrade>{COMPLETE_GRADE}</function>"
        error = status_error(
            400,
            {
                "message": "Failed to call a function. Please adjust your prompt. See "
                "'failed_generation' for more details.",
                "type": "invalid_request_error",
                "code": "tool_use_failed",
                "failed_generation": generation,
            },
        )
        failure = ProviderFailure.of(error)
        self.assertEqual(FailureKind.MALFORMED, failure.kind)
        self.assertEqual(
            "answer", RejectedOutputReader(EvidenceGrade).read(failure.generations).value.route
        )

    def test_the_ways_providers_say_the_output_ran_out(self):
        for message in (
            GROQ_CUT_OFF,
            "Generation stopped: reached max_tokens",
            "The response was cut off because the length limit was reached",
            "finish_reason: length",
            "maximum output tokens hit before the JSON was complete",
            "max_new_tokens reached",
        ):
            with self.subTest(message=message):
                error = status_error(400, {"message": message, "code": None})
                self.assertEqual(FailureKind.TRUNCATED, ProviderFailure.of(error).kind)

    def test_a_cut_off_relayed_by_a_gateway_is_still_a_cut_off(self):
        upstream = {
            "error": {
                "message": GROQ_JSON_FAILED_MESSAGE,
                "code": "json_validate_failed",
                "failed_generation": GROQ_CUT_OFF,
            }
        }
        error = status_error(
            400,
            {
                "message": "Provider returned error",
                "code": 400,
                "metadata": {"raw": json.dumps(upstream)},
            },
        )
        self.assertEqual(FailureKind.TRUNCATED, ProviderFailure.of(error).kind)

    def test_the_context_limit_named_only_by_its_code_is_rejected(self):
        error = status_error(400, {"message": "Bad request", "code": "context_length_exceeded"})
        self.assertEqual(FailureKind.REJECTED, ProviderFailure.of(error).kind)

    def test_a_model_writing_about_token_limits_is_not_a_cut_off(self):
        generation = '{"reason":"max tokens reached in the fee table, context window is fine"'
        failure = ProviderFailure.of(groq_json_failed(generation))
        self.assertEqual(FailureKind.MALFORMED, failure.kind)

    def test_the_clients_response_validation_error_is_malformed(self):
        error = openai.APIResponseValidationError(response=ok_response("not json"), body="not json")
        self.assertEqual(FailureKind.MALFORMED, ProviderFailure.of(error).kind)

    def test_a_json_decode_error_carries_the_text_it_could_not_decode(self):
        error = json.JSONDecodeError("Expecting ',' delimiter", LIVE_FAILED_GENERATION, 10)
        failure = ProviderFailure.of(error)
        self.assertEqual(
            (FailureKind.MALFORMED, (LIVE_FAILED_GENERATION,)), (failure.kind, failure.generations)
        )

    def test_a_parser_failure_without_its_output_is_malformed_with_nothing_to_read(self):
        failure = ProviderFailure.of(OutputParserException("bad", llm_output=None))
        self.assertEqual((FailureKind.MALFORMED, ()), (failure.kind, failure.generations))

    def test_the_reasoning_beside_the_answer_is_never_read_as_the_answer(self):
        """A reasoning model drafts in `reasoning`; only `content` is what it answered."""
        cut = openai.LengthFinishReasonError(
            completion=ChatCompletion.model_validate(
                {
                    **completion(None).model_dump(),
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "length",
                            "message": _message(None, reasoning=COMPLETE_GRADE),
                        }
                    ],
                }
            )
        )
        attached = _parse_error('{"relevance": "strong"}')
        attached.response = httpx.Response(
            200,
            request=httpx.Request("POST", URL),
            json={"choices": [{"index": 0, "message": _message("", reasoning=COMPLETE_GRADE)}]},
        )
        for error in (cut, attached):
            with self.subTest(error=type(error).__name__):
                self.assertNotIn(COMPLETE_GRADE, ProviderFailure.of(error).generations)

    def test_an_attached_response_that_cannot_be_read_is_ignored(self):
        error = _parse_error('{"relevance": "strong"}')
        for response in (
            httpx.Response(200, request=httpx.Request("POST", URL), text="<html>"),
            httpx.Response(200, request=httpx.Request("POST", URL), json=["not", "a", "dict"]),
            "not a response",
        ):
            with self.subTest(response=repr(response)[:30]):
                error.response = response
                self.assertEqual(FailureKind.MALFORMED, ProviderFailure.of(error).kind)

    def test_a_text_found_twice_in_the_chain_is_read_once(self):
        try:
            try:
                raise _parse_error(LIVE_FAILED_GENERATION)
            except ValidationError as cause:
                raise OutputParserException("bad", llm_output=LIVE_FAILED_GENERATION) from cause
        except OutputParserException as error:
            failure = ProviderFailure.of(error)
        self.assertEqual((LIVE_FAILED_GENERATION,), failure.generations)

    def test_a_chain_several_wrappers_deep_is_read_through(self):
        try:
            try:
                try:
                    raise groq_json_failed(LIVE_FAILED_GENERATION)
                except openai.BadRequestError as cause:
                    raise RuntimeError("chain step failed") from cause
            except RuntimeError as cause:
                raise ValueError("graph node failed") from cause
        except ValueError as error:
            failure = ProviderFailure.of(error)
        self.assertEqual((FailureKind.MALFORMED, 400), (failure.kind, failure.status))
        self.assertIn(LIVE_FAILED_GENERATION, failure.generations)

    def test_a_chain_that_loops_or_never_ends_is_read_in_bounded_time(self):
        first, second = RuntimeError("a"), RuntimeError("b")
        first.__cause__, second.__cause__ = second, first
        self.assertEqual(FailureKind.UNKNOWN, ProviderFailure.of(first).kind)

        deepest = error = RuntimeError("0")
        for depth in range(1, 5_000):
            wrapper = RuntimeError(str(depth))
            wrapper.__cause__ = error
            error = wrapper
        started = time.perf_counter()
        self.assertEqual(FailureKind.UNKNOWN, ProviderFailure.of(error).kind)
        self.assertLess(time.perf_counter() - started, 1.0)
        self.assertIsNot(deepest, error)

    def test_json_relayed_inside_json_is_unwrapped_only_so_far(self):
        """Each level of a relayed body is decoded; past a few, the text is left as text
        rather than decoded without end."""
        error_body: dict = {"failed_generation": LIVE_FAILED_GENERATION}
        for _ in range(10):
            error_body = {"metadata": {"raw": json.dumps({"error": error_body})}}
        started = time.perf_counter()
        failure = ProviderFailure.of(status_error(400, {"message": "x", **error_body}))
        self.assertLess(time.perf_counter() - started, 1.0)
        self.assertNotIn(LIVE_FAILED_GENERATION, failure.generations)

    def test_a_body_nested_past_the_interpreters_limit_is_read_not_crashed_on(self):
        """Reading a failure must never be the thing that fails. A generation nested deeper
        than the JSON decoder can recurse, or a body nested deeper than it is worth walking,
        is still a refused output — never a RecursionError in place of the provider's."""
        deep_text = groq_json_failed('{"a":' * 5_000)
        nested: dict = {"failed_generation": LIVE_FAILED_GENERATION}
        for _ in range(900):
            nested = {"detail": nested}
        deep_body = status_error(400, {"message": GROQ_JSON_FAILED_MESSAGE, **nested})
        for name, error in (("deep generation", deep_text), ("deep body", deep_body)):
            with self.subTest(name):
                self.assertEqual(FailureKind.MALFORMED, ProviderFailure.of(error).kind)

    def test_describe_names_the_error_and_how_the_longest_text_ended(self):
        self.assertEqual("RuntimeError", ProviderFailure.of(RuntimeError("bug")).describe())
        described = ProviderFailure.of(groq_json_failed(LIVE_FAILED_GENERATION)).describe()
        self.assertTrue(
            described.startswith("BadRequestError status=400 code=json_validate_failed")
        )
        self.assertIn(f"output={len(LIVE_FAILED_GENERATION)} chars", described)
        self.assertTrue(described.endswith(f"{LIVE_FAILED_GENERATION[-60:]!r}"))


class _Model:
    def __init__(self, *outcomes):
        self._outcomes = list(outcomes)
        self.calls = 0
        self.schemas = []
        self.messages = []

    def with_structured_output(self, schema):
        self.schemas.append(schema)
        return self

    def invoke(self, messages):
        self.calls += 1
        self.messages.append(messages)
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


class TheOneRetryIsTheSameQuestionAskedOnce(unittest.TestCase):
    """What the retry is allowed to change (the model it asks) and what it is not (the
    schema, the messages, the number of calls) — and that nothing it does outlives it."""

    def test_both_attempts_ask_for_the_same_schema_with_the_same_messages(self):
        messages = [{"role": "user", "content": "grade these snippets"}]
        first, retry = _Model(length_error()), _RetryModel(_Model(_GRADE))
        _call(retry).invoke(first, messages)

        self.assertEqual([EvidenceGrade], first.schemas)
        self.assertEqual([EvidenceGrade], retry.model.schemas)
        self.assertIs(messages, first.messages[0])
        self.assertIs(messages, retry.model.messages[0])

    def test_a_cut_off_that_only_lost_its_brace_is_used_without_asking_again(self):
        """Cut off exactly at the last character: every field was written, so the grade
        is whole, and the note says what the provider called it."""
        model, retry = _Model(length_error(LIVE_FAILED_GENERATION)), _RetryModel(_Model(_GRADE))
        result = _call(retry).invoke(model, [])

        self.assertEqual(
            ([1, 3], 1, 0), (result.value.supporting_chunks, result.attempts, retry.built)
        )
        self.assertEqual(
            ("test grading recovered from a truncated response (closing brace restored)",),
            result.notes,
        )

    def test_each_way_of_recovering_says_which_it_was(self):
        for text, words in (
            (COMPLETE_GRADE, "the refused text was already a valid object"),
            (f"```json\n{COMPLETE_GRADE}\n```", "object found inside surrounding text"),
            (LIVE_FAILED_GENERATION, "closing brace restored"),
        ):
            with self.subTest(words=words):
                result = _call().invoke(_Model(groq_json_failed(text)), [])
                self.assertEqual(
                    (f"test grading recovered from a malformed response ({words})",), result.notes
                )

    def test_what_the_second_attempt_cannot_fix_is_raised_as_it_came(self):
        for name, second in {
            "rate limit": status_error(429, {"message": "Rate limit reached", "code": None}),
            "server": status_error(503, {"message": "Service unavailable", "code": None}),
            "content filter": openai.ContentFilterFinishReasonError(),
            "a bug": RuntimeError("bug"),
        }.items():
            with self.subTest(name):
                retry = _RetryModel(_Model(second))
                with self.assertRaises(type(second)) as raised:
                    _call(retry).invoke(_Model(length_error()), [])
                self.assertIs(second, raised.exception)
                self.assertEqual(1, retry.model.calls)

    def test_the_second_failure_does_not_carry_the_first_as_its_context(self):
        """The retry runs outside the first failure's handler, so the error raised is the
        provider's second answer alone, and is read for that alone."""
        first, second = length_error(), groq_json_failed(_UNSALVAGEABLE)
        with self.assertRaises(openai.BadRequestError) as raised:
            _call(_RetryModel(_Model(second))).invoke(_Model(first), [])

        chain, link = [], raised.exception
        while link is not None:
            chain.append(link)
            link = link.__cause__ or link.__context__
        self.assertNotIn(first, chain)

    def test_an_interrupt_is_never_caught_or_retried(self):
        for interrupt in (KeyboardInterrupt(), SystemExit(1)):
            with self.subTest(interrupt=type(interrupt).__name__):
                retry = _RetryModel(_Model(_GRADE))
                with self.assertRaises(type(interrupt)):
                    _call(retry).invoke(_Model(interrupt), [])
                self.assertEqual(0, retry.built)

    def test_a_failure_not_retried_is_logged_once_as_such(self):
        with self.assertLogs("backend.structured_call", "WARNING") as logs:
            with self.assertRaises(openai.AuthenticationError):
                _call(_RetryModel(_Model(_GRADE))).invoke(
                    _Model(
                        status_error(401, {"message": "Invalid API Key", "code": "invalid_api_key"})
                    ),
                    [],
                )
        self.assertEqual(1, len(logs.records))
        self.assertIn(
            "test grading failed (rejected: AuthenticationError status=401", logs.output[0]
        )
        self.assertIn("not retried here", logs.output[0])

    def test_giving_up_is_logged_with_the_second_failure(self):
        with self.assertLogs("backend.structured_call", "WARNING") as logs:
            with self.assertRaises(openai.BadRequestError):
                _call(_RetryModel(_Model(groq_json_failed(_UNSALVAGEABLE)))).invoke(
                    _Model(groq_json_failed(GROQ_CUT_OFF)), []
                )
        self.assertEqual(2, len(logs.records))
        self.assertIn("asking once more", logs.output[0])
        self.assertIn("test grading failed again (malformed:", logs.output[1])
        self.assertIn("giving up", logs.output[1])

    def test_a_retry_model_that_cannot_be_built_is_logged_with_why(self):
        with self.assertLogs("backend.structured_call", "WARNING") as logs:
            with self.assertRaises(openai.LengthFinishReasonError):
                _call(_RetryModel(fails=True)).invoke(_Model(length_error()), [])
        record = next(r for r in logs.records if "could not be built" in r.getMessage())
        self.assertIsNotNone(record.exc_info)

    def test_a_generation_too_deep_to_decode_is_still_asked_for_again(self):
        retry = _RetryModel(_Model(_GRADE))
        result = _call(retry).invoke(_Model(groq_json_failed('{"a":' * 5_000)), [])
        self.assertEqual((_GRADE, 2), (result.value, result.attempts))

    def test_a_whole_grade_logs_nothing(self):
        logger = logging.getLogger("backend.structured_call")
        with self.assertNoLogs(logger, "DEBUG"):
            _call(_RetryModel(_Model(_GRADE))).invoke(_Model(_GRADE), [])

    def test_one_call_object_serves_concurrent_turns_without_sharing_their_outcomes(self):
        """The grader holds one `StructuredCall` for every turn; nothing of one turn may
        reach another."""
        call = StructuredCall(
            EvidenceGrade,
            purpose="test grading",
            retry_model=lambda: _Model(_GRADE),
        )
        outcomes = [
            _GRADE,
            groq_json_failed(LIVE_FAILED_GENERATION),
            groq_json_failed(GROQ_CUT_OFF),
        ] * 20

        def _turn(outcome):
            return call.invoke(_Model(outcome), [])

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(_turn, outcomes))

        for outcome, result in zip(outcomes, results):
            expected = (
                ((), 1)
                if outcome is _GRADE
                else (
                    ("test grading recovered from a malformed response (closing brace restored)",),
                    1,
                )
                if outcome.body["failed_generation"] == LIVE_FAILED_GENERATION
                else (("test grading retried once after a truncated response",), 2)
            )
            self.assertEqual(expected, (result.notes, result.attempts))


if __name__ == "__main__":
    unittest.main()
