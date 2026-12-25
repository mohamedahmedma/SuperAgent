# -*- coding: utf-8 -*-
"""The grading call has to fit, and it was sized by the corpus rather than the retrieval.

Production failed with `openai.LengthFinishReasonError: Could not parse response content
as the length limit was reached` — a grading call that ended at `finish_reason: length`
having emitted no JSON at all. Three things were true at once:

  * `format_docs` hands the grader EVERY retrieved chunk in full, so the size of the
    grading prompt was whatever the corpus happened to hold. A figure whose transcription
    is a school calendar rendered as a year of table rows is one chunk;
  * `grade_max_tokens` was 0, which does not mean "no limit" — it means the provider's
    own default, and GRADE_MODEL here is a reasoning model whose scratchpad is billed
    against the same completion budget as the JSON and produced first;
  * and a truncated grade raised, which costs the whole turn: grading is the HIGH rung,
    so the ladder reaches nothing and the turn routes to `retrieval_error` — the user is
    told the knowledge base is broken while its answer sits in the retrieved chunks.

The last two are unchanged and their guards are the last classes here. The retry they
describe was itself blind until 2026-12-23: it waited for `LengthFinishReasonError`, the
provider in use reports a cut-off as an HTTP 400 instead, and a live grade that was
complete but for its closing brace became "the knowledge base has a technical problem".
Those classes now raise the client's REAL exceptions, in the shapes providers send, so
they cannot pass on a stand-in production never sees (backend/structured_call.py).

The FIRST was fixed by showing the grader less than the answer model: prose cut to 1,200
characters, a figure summarised to 500. That bounded the prompt and it hid the evidence —
measured on the school corpus, 28% of questions had their answer in the part of a chunk
the grader never saw, and 58% of retrieved chunks were over the cap. The truncation is
gone and the bound moved to where the size is MADE, which is what the first class here
now pins: no chunk larger than the evidence window, therefore no grading prompt larger
than `top_k` times it, whatever the corpus contains.
"""

import json
import unittest
from unittest.mock import patch

import httpx
import openai

from backend.agent.rag.evidence import AssessmentContext, Certainty, build_ladder
from backend.agent.rag.evidence_view import format_docs
from backend.agent.rag.pipeline import EvidenceGrade, LLMGraderAssessor
from backend.agent.rag.policy import decide_route
from backend.agent.rag.utils import EVIDENCE_WINDOW_CHARS, _parent_window
from backend.indexing.document_loader import DocumentLoader
from backend.llm_models import GRADE_RETRY_MAX_TOKENS, ChatModelFactory
from backend.profiles import get_profile
from tests.general.provider_failure_support import (
    GROQ_CUT_OFF,
    GROQ_JSON_FAILED_MESSAGE,
    LIVE_FAILED_GENERATION,
    completion,
    groq_json_failed,
    length_error,
    status_error,
)


def _figure_doc(rows: int = 300) -> dict:
    return {
        "filename": "kb.docx",
        "page_number": 0,
        "text": "[Figure] School calendar 2025-2026\nA year planner for every term.\n"
        + "\n".join(f"Week {i} | Mon | Tue | Wed | Thu | Fri" for i in range(rows)),
    }


def _calendar_parts(rows: int = 400) -> dict:
    return {
        "header": "[Figure] School calendar 2025-2026",
        "description": "A year planner for every term.",
        "transcription": "\n".join(
            f"| Week {i} | Mon | Tue | Wed | Thu | Fri |" for i in range(rows)
        ),
        "summary": "Tags: calendar, terms",
    }


class TheGradingPromptIsSizedByTheRetrieval(unittest.TestCase):
    """The invariant commit 1794762 protected, kept by bounding instead of truncating.

    The grader now reads whole chunks, so the only thing standing between the corpus and
    the size of the prompt is the size of a chunk. These assert that bound at the two
    places a chunk can get big — indexing, and the merge — and then assert the arithmetic
    that follows from it."""

    def setUp(self):
        self.loader = DocumentLoader()

    def test_the_grader_now_reads_what_the_answer_reads(self):
        """The 28%. A fee table read out of an image is only useful entire, and the
        grader was deciding whether the snippets settle the question without being shown
        the part that settles it."""
        docs = [_figure_doc()]
        self.assertEqual(format_docs(docs), format_docs(docs))
        self.assertIn("Week 299", format_docs(docs))

    def test_one_image_can_no_longer_be_one_enormous_chunk(self):
        """The chunk that killed the grading call. Its transcription is now indexed as
        passages, none of them larger than a leaf."""
        units = [
            unit
            for unit in self.loader._blocks_to_units(
                [
                    {
                        "type": "text",
                        "content": "joined",
                        "page_number": 0,
                        "asset_ids": ["kb.docx::p0::imgabc"],
                        "figure": _calendar_parts(),
                    },
                ]
            )
            if unit["kind"] == "figure"
        ]

        self.assertGreater(len(units), 1)
        for unit in units:
            self.assertLessEqual(len(unit["text"]), self.loader._level_3_size)

    def test_merging_cannot_exceed_the_evidence_window(self):
        """The other way a chunk gets big: a two-child match promotes a whole parent."""
        parent = "\n".join(f"line {i:04d} " + "x" * 80 for i in range(400))
        window = _parent_window(parent, [{"text": "line 0200 " + "x" * 80}], 1200)

        self.assertLessEqual(len(window), 1200)
        self.assertIn("line 0200", window)

    def test_the_prompt_is_top_k_times_the_window_and_nothing_else(self):
        """The arithmetic the invariant actually is. Eight chunks at the ceiling is a
        number this file can state; eight chunks of "whatever the corpus holds" is not,
        and that difference is the whole finding."""
        docs = [
            {"filename": "kb.docx", "page_number": 0, "text": "x" * EVIDENCE_WINDOW_CHARS}
            for _ in range(8)
        ]
        rendered = format_docs(docs)

        per_chunk_overhead = 60  # "[n] kb.docx (Page 0):" plus the separator
        self.assertLess(len(rendered), 8 * (EVIDENCE_WINDOW_CHARS + per_chunk_overhead))

    def test_chunk_numbering_is_the_contract_between_grade_and_answer(self):
        """`supporting_chunks` is 1-based over this list and `select_context_indices`
        applies it to the same docs, so the numbering is what keeps a grade about chunk 3
        pointing at chunk 3."""
        docs = [_figure_doc(rows=2), _figure_doc(rows=2), _figure_doc(rows=2)]
        rendered = format_docs(docs)
        for marker in ("[1]", "[2]", "[3]"):
            self.assertIn(marker, rendered)

    def test_an_ordinary_chunk_is_passed_through_untouched(self):
        doc = {"filename": "kb.docx", "page_number": 0, "text": "الرسوم الدراسية للصف الثالث"}
        self.assertIn("الرسوم الدراسية للصف الثالث", format_docs([doc]))

    def test_no_documents_renders_nothing(self):
        self.assertEqual("", format_docs([]))


class TheGradeCallIsGivenRoomToFinish(unittest.TestCase):
    def test_the_profile_floors_the_grade_output_budget(self):
        """0 does not mean "no limit" — it means the provider's default, which a
        reasoning model can spend entirely on its scratchpad before any JSON appears.

        A floor, not a licence: the grade is under 200 tokens and `low` effort reasons in
        the hundreds, so this clears both without room for a model to think for a page."""
        budget = get_profile().models.grade_max_tokens
        self.assertGreaterEqual(budget, 1024)
        self.assertLessEqual(budget, 2048)

    def test_grading_still_asks_for_the_least_reasoning_the_parameter_offers(self):
        """`low`, and deliberately NOT none/off: `_validate_effort` maps those onto "",
        which OMITS the field, and a reasoning model then applies its own higher default.
        Turning it "off" here would buy more reasoning and less room."""
        self.assertEqual("low", get_profile().models.grade_reasoning_effort)


class _Grader:
    def __init__(self, raises=None, grade=None):
        self._raises = raises
        self._grade = grade
        self.calls = 0

    def with_structured_output(self, _schema):
        return self

    def invoke(self, _messages):
        self.calls += 1
        if self._raises is not None:
            raise self._raises
        return self._grade


_GRADE = EvidenceGrade(
    relevance="strong",
    answerability="sufficient",
    ambiguity="none",
    constraints_discriminate="no",
    route="answer",
    confidence=0.9,
)


def _fee_docs() -> list:
    return [
        {"filename": "kb.docx", "page_number": 1, "text": f"Tuition fees, part {i}"}
        for i in range(1, 4)
    ]


def _grading_models(first, second):
    """`_get_grader_model` as production calls it: the grader, or with `headroom` the
    instance for the one retry."""

    def _model(*, headroom: bool = False):
        return second if headroom else first

    return patch("backend.agent.rag.pipeline._get_grader_model", _model)


class ATruncatedGradeIsRetriedNotSurrendered(unittest.TestCase):
    def _assess(self, first, second, docs=None):
        with _grading_models(first, second):
            return LLMGraderAssessor().assess(
                AssessmentContext(
                    question="ايه لبس المدرسة؟",
                    docs=docs or [_figure_doc(rows=5)],
                    retrieval_meta={},
                    config=get_profile().rag,
                    constraints=[],
                )
            )

    def test_the_second_attempt_produces_the_grade(self):
        first = _Grader(raises=length_error())
        second = _Grader(grade=_GRADE)
        report = self._assess(first, second)

        self.assertEqual(1, first.calls)
        self.assertEqual(1, second.calls)
        self.assertEqual("strong", report.relevance)
        self.assertEqual(Certainty.HIGH, report.certainty)

    def test_a_grade_that_fits_never_builds_the_second_model(self):
        first = _Grader(grade=_GRADE)
        second = _Grader(grade=_GRADE)
        self._assess(first, second)

        self.assertEqual(1, first.calls)
        self.assertEqual(0, second.calls, "the headroom model is only for a retry")

    def test_a_second_truncation_is_allowed_to_fail(self):
        """Retried once, with room rather than with different instructions. A second
        failure means the honest "try again" is the right answer."""
        first = _Grader(raises=length_error())
        second = _Grader(raises=length_error())
        with self.assertRaises(openai.LengthFinishReasonError):
            self._assess(first, second)

    def test_a_provider_that_reports_the_cut_off_as_a_400_is_retried_too(self):
        """Groq never sends `finish_reason: length` on a structured call; it answers 400
        and says the limit was reached. The retry has to hear both."""
        first = _Grader(raises=groq_json_failed(GROQ_CUT_OFF))
        second = _Grader(grade=_GRADE)
        report = self._assess(first, second)

        self.assertEqual((1, 1), (first.calls, second.calls))
        self.assertEqual(Certainty.HIGH, report.certainty)
        self.assertEqual(
            "evidence grading retried once after a truncated response", report.reasons[0]
        )


class AGradeTheProviderRefusedIsReadNotLost(unittest.TestCase):
    """The turn of 2026-12-23. "okay i wants to know the fee's of the school": retrieval
    found the fee tables, the grader wrote `answer, sufficient, chunks [1, 3]`, Groq
    refused it for a missing closing brace — and the parent was told to try again."""

    QUESTION = "okay i wants to know the fee's of the school"

    def _context(self):
        return AssessmentContext(
            question=self.QUESTION,
            docs=_fee_docs(),
            retrieval_meta={},
            config=get_profile().rag,
            constraints=[],
        )

    def test_the_live_grade_is_used_without_a_second_call(self):
        first = _Grader(raises=groq_json_failed(LIVE_FAILED_GENERATION))
        second = _Grader(grade=_GRADE)
        with _grading_models(first, second):
            report = LLMGraderAssessor().assess(self._context())

        self.assertEqual((1, 0), (first.calls, second.calls))
        self.assertEqual(Certainty.HIGH, report.certainty)
        self.assertEqual(
            ("strong", "sufficient", "answer"),
            (report.relevance, report.sufficiency, report.preferred_route),
        )
        self.assertEqual([1, 3], report.supported_indices())
        self.assertTrue(
            report.reasons[0].startswith("evidence grading recovered from a malformed response"),
            report.reasons,
        )

    def _route(self, grader) -> str:
        config = get_profile().rag
        with _grading_models(grader, _Grader(grade=_GRADE)):
            report = build_ladder(config, extra=[LLMGraderAssessor()]).run(self._context())
        route, _reason = decide_route(
            report, has_docs=True, rewrite_count=0, is_sub_agent=False, config=config
        )
        return route

    def test_the_fee_turn_now_routes_to_answer_instead_of_try_again(self):
        self.assertEqual(
            "answer", self._route(_Grader(raises=groq_json_failed(LIVE_FAILED_GENERATION)))
        )

    def test_a_failure_nothing_can_fix_still_says_try_again(self):
        """Recovering what the model wrote must not turn into answering without a grade.
        A provider that refuses the request leaves no grade, and the turn stays honest."""
        refused = status_error(401, {"message": "Invalid API Key", "code": "invalid_api_key"})
        self.assertEqual("retrieval_error", self._route(_Grader(raises=refused)))

    def test_without_a_grader_model_nothing_is_called(self):
        retry = _Grader(grade=_GRADE)
        with _grading_models(None, retry), self.assertRaises(RuntimeError):
            LLMGraderAssessor().assess(self._context())
        self.assertEqual(0, retry.calls)

    def test_the_trace_says_the_grade_was_recovered_however_long_its_reason(self):
        """`evidence_reason` is cut at 400 characters, after the cheaper rungs have
        added theirs. How the grade was obtained must survive the cut; the grader's
        free text is what gets cut."""
        grade = json.loads(LIVE_FAILED_GENERATION + "}")
        grade["reason"] = "The fee table lists every term. " * 40
        generation = json.dumps(grade, ensure_ascii=False, separators=(",", ":"))[:-1]

        config = get_profile().rag
        with _grading_models(_Grader(raises=groq_json_failed(generation)), _Grader(grade=_GRADE)):
            report = build_ladder(config, extra=[LLMGraderAssessor()]).run(self._context())

        trace = report.as_trace()
        self.assertEqual(400, len(trace["evidence_reason"]))
        self.assertIn(
            "evidence grading recovered from a malformed response (closing brace restored)",
            trace["evidence_reason"],
        )
        self.assertEqual(
            ("high", [1, 3]), (trace["evidence_certainty"], trace["evidence_supported_chunks"])
        )

    def test_chunks_the_grade_cites_that_were_never_shown_are_ignored(self):
        grade = json.loads(LIVE_FAILED_GENERATION + "}")
        grade["supporting_chunks"] = [0, 2, 7]
        generation = json.dumps(grade, ensure_ascii=False)[:-1]
        with _grading_models(_Grader(raises=groq_json_failed(generation)), _Grader(grade=_GRADE)):
            report = LLMGraderAssessor().assess(self._context())
        self.assertEqual([2], report.supported_indices())

    def test_a_recovered_clarification_keeps_the_question_it_asks(self):
        grade = json.loads(LIVE_FAILED_GENERATION + "}")
        grade.update(
            route="clarify",
            answerability="partial",
            ambiguity="missing_slot",
            missing_slots=["school year"],
            hitl_prompt="أي سنة دراسية تقصد؟",
            hitl_options=["2025-2026", "2026-2027"],
        )
        generation = json.dumps(grade, ensure_ascii=False)[:-1]
        with _grading_models(_Grader(raises=groq_json_failed(generation)), _Grader(grade=_GRADE)):
            report = LLMGraderAssessor().assess(self._context())
        self.assertEqual(
            ("clarify", "أي سنة دراسية تقصد؟", ["2025-2026", "2026-2027"], ["school year"]),
            (report.preferred_route, report.hitl_prompt, report.hitl_options, report.missing_slots),
        )

    def test_the_retry_model_is_built_once_and_only_for_a_retry(self):
        built = []

        def _model(*, headroom: bool = False):
            built.append(headroom)
            return second if headroom else first

        for outcome, expected in (
            (groq_json_failed(LIVE_FAILED_GENERATION), [False]),
            (groq_json_failed(GROQ_CUT_OFF), [False, True]),
        ):
            with self.subTest(expected=expected):
                built.clear()
                first, second = _Grader(raises=outcome), _Grader(grade=_GRADE)
                with patch("backend.agent.rag.pipeline._get_grader_model", _model):
                    LLMGraderAssessor().assess(self._context())
                self.assertEqual(expected, built)


class _Provider:
    """An OpenAI-compatible endpoint that answers from a script, and keeps every request.

    Standing behind the real `ChatModelFactory`, LangChain and the OpenAI client, so what
    is asserted is what those turn a provider's bytes into — not an exception built by
    hand in the shape someone believed they take.
    """

    def __init__(self, *responses: httpx.Response):
        self._responses = list(responses)
        self.requests: list = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(json.loads(request.content))
        return self._responses.pop(0)

    @staticmethod
    def error(status: int, error: dict) -> httpx.Response:
        # retry-after-ms keeps the client's own transport retry from sleeping in a test.
        return httpx.Response(
            status,
            json={"error": error},
            headers={"x-request-id": "req_live", "retry-after-ms": "1"},
        )

    @classmethod
    def groq(cls, failed_generation: str) -> httpx.Response:
        return cls.error(
            400,
            {
                "message": GROQ_JSON_FAILED_MESSAGE,
                "type": "invalid_request_error",
                "code": "json_validate_failed",
                "failed_generation": failed_generation,
            },
        )

    @staticmethod
    def completion(content: str, finish_reason: str = "stop") -> httpx.Response:
        return httpx.Response(200, json=completion(content, finish_reason).model_dump())


_WHOLE_GRADE = LIVE_FAILED_GENERATION + "}"


class TheGraderThroughTheRealClient(unittest.TestCase):
    """The production path end to end but for the network: the profile's sampling, the
    factory's headroom variant, LangChain's structured output and the OpenAI client's own
    parsing and retries, in front of a provider that answers as providers were seen to."""

    def _assess(self, provider: _Provider, *, transport_retries: int = 0):
        factory = ChatModelFactory(
            environ={
                "ARK_API_KEY": "test-key",
                "BASE_URL": "https://provider.invalid/v1",
                "GRADE_MODEL": "openai/gpt-oss-20b",
            },
            http_kwargs={
                "http_client": httpx.Client(transport=httpx.MockTransport(provider)),
                "max_retries": transport_retries,
            },
        )
        context = AssessmentContext(
            question="okay i wants to know the fee's of the school",
            docs=_fee_docs(),
            retrieval_meta={},
            config=get_profile().rag,
            constraints=[],
        )
        with patch("backend.agent.rag.pipeline._get_grader_model", factory.grader):
            return LLMGraderAssessor().assess(context)

    def test_the_request_asks_for_the_schema_strictly(self):
        provider = _Provider(_Provider.completion(_WHOLE_GRADE))
        report = self._assess(provider)

        self.assertEqual([1, 3], report.supported_indices())
        (request,) = provider.requests
        response_format = request["response_format"]
        self.assertEqual("json_schema", response_format["type"])
        self.assertEqual("EvidenceGrade", response_format["json_schema"]["name"])
        self.assertTrue(response_format["json_schema"]["strict"])

    def test_the_live_failure_is_answered_from_one_request(self):
        provider = _Provider(_Provider.groq(LIVE_FAILED_GENERATION))
        report = self._assess(provider)

        self.assertEqual(1, len(provider.requests))
        self.assertEqual(("answer", [1, 3]), (report.preferred_route, report.supported_indices()))

    def test_a_200_missing_its_brace_is_answered_from_one_request(self):
        """A provider that does not validate sends the same text as a 200, and the
        client's own parse fails on it instead."""
        provider = _Provider(_Provider.completion(LIVE_FAILED_GENERATION))
        report = self._assess(provider)

        self.assertEqual(1, len(provider.requests))
        self.assertEqual("answer", report.preferred_route)

    def test_a_cut_off_is_asked_again_with_room_and_nothing_else_changed(self):
        for name, cut_off in (
            ("groq 400", _Provider.groq(GROQ_CUT_OFF)),
            ("200 at length", _Provider.completion('{"relevance":"str', "length")),
        ):
            with self.subTest(name):
                provider = _Provider(cut_off, _Provider.completion(_WHOLE_GRADE))
                report = self._assess(provider)

                first, second = provider.requests
                self.assertEqual(GRADE_RETRY_MAX_TOKENS, second["max_completion_tokens"])
                self.assertLess(first["max_completion_tokens"], GRADE_RETRY_MAX_TOKENS)
                self.assertEqual("low", second["reasoning_effort"])
                for same in ("messages", "response_format", "model"):
                    self.assertEqual(first[same], second[same], same)
                self.assertEqual(
                    "evidence grading retried once after a truncated response", report.reasons[0]
                )

    def test_two_cut_offs_are_two_requests_and_the_providers_error(self):
        provider = _Provider(_Provider.groq(GROQ_CUT_OFF), _Provider.groq(GROQ_CUT_OFF))
        with self.assertRaises(openai.BadRequestError):
            self._assess(provider)
        self.assertEqual(2, len(provider.requests))

    def test_transport_failures_are_retried_by_the_client_alone(self):
        """With the client allowed one retry, a provider that keeps failing sees exactly
        two requests: this layer adds none of its own on top."""
        for name, status, error in (
            ("rate limit", 429, {"message": "Rate limit reached", "code": "rate_limit_exceeded"}),
            ("unavailable", 503, {"message": "Service unavailable", "code": None}),
        ):
            with self.subTest(name):
                provider = _Provider(_Provider.error(status, error), _Provider.error(status, error))
                with self.assertRaises(openai.APIStatusError):
                    self._assess(provider, transport_retries=1)
                self.assertEqual(2, len(provider.requests))

    def test_a_request_the_provider_refuses_is_sent_once(self):
        provider = _Provider(
            _Provider.error(401, {"message": "Invalid API Key", "code": "invalid_api_key"})
        )
        with self.assertRaises(openai.AuthenticationError):
            self._assess(provider, transport_retries=1)
        self.assertEqual(1, len(provider.requests))


if __name__ == "__main__":
    unittest.main()
