"""One structured model call, and what to do when the provider mangles its answer.

Measured on the grading call (2026-12-23, `openai/gpt-oss-20b` on Groq, strict
json_schema): a grade costs ~160 output tokens of its 1,536, and a live turn still failed
with HTTP 400 `json_validate_failed` whose `failed_generation` was the whole grade minus
its final `}`. That grade said `answer, sufficient, chunks [1, 3]`; the parent was told the
knowledge base had a technical problem. The retry written for a cut-off grade never ran
either: it waited for `LengthFinishReasonError`, which is how the OpenAI SDK reports a 200
that stopped at `finish_reason: length`, and Groq never sends that — it reports a cut-off
as a 400 too, with the explanation where the generation would be.

So nothing here is keyed to one provider. A failed call is read for two things that every
OpenAI-compatible provider exposes somewhere:

  * WHAT KIND of failure it is (`FailureKind`) — from the exception's type first, and from
    the provider's own words only where a type cannot say;
  * WHAT THE MODEL WROTE, wherever the failure carries it: an error body (Groq's
    `failed_generation`, or a gateway relaying its upstream's error as a JSON string), the
    partial completion inside `LengthFinishReasonError`, the input of a parse error, or
    the raw response LangChain attaches to an exception raised while parsing.

and then, in this order:

  1. If the model's text holds the schema's object with every field written, that object
     is the answer, and no second call is made. The schema is the arbiter, not the
     provider's verdict.
  2. If the failure is about the OUTPUT — cut off, or unusable — the call is made once
     more with the retry model (for the grader: the same model with more output room).
  3. Anything else is raised as it came: a refusal, a request that cannot succeed
     however often it is sent, and anything this module does not recognise.

Transport failures — timeouts, dropped connections, 429, 5xx — are deliberately NOT
retried here. The shared provider client already retries them on the profile's
`rag.model_retry_*` budget (backend/llm_http.py), and a retry stacked on that retry is
how one call once became 6 requests and 126 seconds.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Generic, Iterable, Iterator, Optional, Tuple, Type, TypeVar

import httpx
import openai
from pydantic import BaseModel, ValidationError

logger = logging.getLogger(__name__)

SchemaT = TypeVar("SchemaT", bound=BaseModel)


# Imported defensively, as the grading path always has: reading a failure must never be
# the thing that fails, and a client upgrade that renamed one of these would otherwise
# turn every structured call into an ImportError at startup.
try:  # pragma: no cover - depends on the installed client
    from openai import LengthFinishReasonError as _LengthFinish
except Exception:  # pragma: no cover
    _LengthFinish = ()
try:  # pragma: no cover
    from openai import ContentFilterFinishReasonError as _ContentFilter
except Exception:  # pragma: no cover
    _ContentFilter = ()
try:  # pragma: no cover
    from langchain_core.exceptions import ContextOverflowError as _ContextOverflow
except Exception:  # pragma: no cover
    _ContextOverflow = ()
try:  # pragma: no cover
    from langchain_core.exceptions import OutputParserException as _OutputParser
except Exception:  # pragma: no cover
    _OutputParser = ()

#: LangChain raises this when a structured response carries a refusal. Matched by name,
#: because importing langchain_openai to recognise one exception would make reading a
#: failure import a provider package.
_REFUSAL_CLASS_NAMES = frozenset({"OpenAIRefusalError"})


class FailureKind(str, Enum):
    """What went wrong with one structured call, as far as acting on it is concerned."""

    #: The output ceiling ended the generation before the object was finished.
    TRUNCATED = "truncated"
    #: A generation arrived and does not fit the schema: broken JSON, a missing field, a
    #: value outside its enum.
    MALFORMED = "malformed"
    #: The model or the provider declined to answer: a refusal, a content filter.
    REFUSED = "refused"
    #: The request itself cannot succeed, however often it is sent: credentials, an unknown
    #: model, an unsupported parameter, a prompt longer than the context.
    REJECTED = "rejected"
    #: Transport or capacity: timeouts, dropped connections, 429, 5xx. The provider client
    #: retries these; this module never does.
    TRANSIENT = "transient"
    #: Anything this module does not recognise — a bug in the caller included.
    UNKNOWN = "unknown"

    @property
    def retryable(self) -> bool:
        """Whether asking again can bring back a different OUTPUT.

        Only the two failures that are about the output qualify. The rest would be sent,
        unchanged, into the same wall — and a prompt that is too long is made worse, not
        better, by the larger output allowance a retry is given.
        """
        return self in (FailureKind.TRUNCATED, FailureKind.MALFORMED)


#: The PROMPT exceeds the model's context. Read before the output ceiling: the two share
#: their vocabulary ("tokens", "length", "maximum"), and more output room helps only one of
#: them — this one it makes worse.
_PROMPT_TOO_LONG = re.compile(
    r"context[ _-]?(length|window)|prompt is too long|too many (input|prompt) tokens"
    r"|input tokens exceed|reduce the length of the (messages|prompt|input)",
    re.IGNORECASE,
)

#: The OUTPUT reached its ceiling, in the words providers use when they report that as an
#: error rather than as `finish_reason: length`. Groq: "max completion tokens reached before
#: generating a valid document". "Reached", never "exceeds": a request that asks for more
#: than a model allows is worded as exceeding, and it is not a cut-off.
_OUTPUT_LIMIT = re.compile(
    r"max(imum)?[ _-]?(completion|output|new)?[ _-]?tokens?\b[^.]{0,40}?\b(reached|hit)\b"
    r"|\b(reached|hit)\b[^.]{0,40}?\bmax(imum)?[ _-]?(completion|output|new)?[ _-]?tokens?"
    r"|length limit (was )?reached|finish_reason\W{0,3}length",
    re.IGNORECASE,
)

#: The request is refused as such: a parameter, a schema or a model the provider does not
#: offer. Sending it again sends the same refusal.
_REQUEST_REFUSED = re.compile(
    r"not supported|unsupported|does not support|unknown (parameter|field|model)"
    r"|unrecognized|invalid schema|model_not_available"
    r"|model[^.]{0,60}\b(not found|does not exist|not available|decommissioned)",
    re.IGNORECASE,
)

#: A generation was produced and refused for what it said. Groq's code is
#: `json_validate_failed`; other providers word it their own way, so this tests the
#: subject rather than a code.
_OUTPUT_REFUSED = re.compile(r"json|schema|generat|pars(e|ing)|structured", re.IGNORECASE)

#: Statuses whose meaning does not depend on the words that come with them.
_STATUS_REJECTED = frozenset({401, 403, 404, 409, 413})
_STATUS_TRANSIENT = frozenset({408, 429})

#: Keys of an error body that hold the provider's own words rather than the model's.
_PROVIDER_KEYS = frozenset({"message", "code", "type", "param"})

#: How far to follow `__cause__` / `__context__`, and how deep to unwrap JSON relayed as a
#: string inside JSON. Both only need to reach a wrapper or two; the bounds keep a
#: pathological error from costing more than the call it describes.
_CHAIN_DEPTH = 5
_NESTING_DEPTH = 3
#: How deep an error body's own objects and lists are walked. Provider bodies are a few
#: levels deep; the bound keeps a hostile one from costing a RecursionError.
_BODY_DEPTH = 32

#: What decoding text that only LOOKS like JSON can raise. A generation nested deeper than
#: the interpreter can recurse ('{"a":' a few thousand times) makes the decoder raise
#: RecursionError, not ValueError — and reading a failure must never be what fails.
_UNDECODABLE = (ValueError, RecursionError)


@dataclass(frozen=True)
class ProviderFailure:
    """One failed structured call, read for what can be done about it."""

    error: BaseException
    kind: FailureKind
    #: Texts the failure carries that may be the model's own output, in the order found.
    generations: Tuple[str, ...] = ()
    status: Optional[int] = None
    code: Optional[str] = None
    request_id: Optional[str] = None

    @classmethod
    def of(cls, error: BaseException) -> "ProviderFailure":
        chain = cls._chain(error)
        generations = tuple(dict.fromkeys(text for link in chain for text in cls._outputs(link)))
        kind = FailureKind.UNKNOWN
        # The outermost link that says what it is decides. A wrapper raised `from` a
        # parse error is a parse error; a bug in the caller has no such cause, and stays
        # UNKNOWN.
        for link in chain:
            kind = cls._kind(link, generations)
            if kind is not FailureKind.UNKNOWN:
                break
        status_error = next(
            (link for link in chain if isinstance(link, openai.APIStatusError)), None
        )
        return cls(
            error=error,
            kind=kind,
            generations=generations,
            status=getattr(status_error, "status_code", None),
            code=cls._code(status_error),
            request_id=getattr(status_error, "request_id", None),
        )

    def describe(self) -> str:
        """One line for a log: the error, what the provider called it, and how the
        model's text ended — the end is where a broken object breaks."""
        parts = [type(self.error).__name__]
        if self.status is not None:
            parts.append(f"status={self.status}")
        if self.code:
            parts.append(f"code={self.code}")
        if self.request_id:
            parts.append(f"request_id={self.request_id}")
        if self.generations:
            longest = max(self.generations, key=len)
            parts.append(f"output={len(longest)} chars ending {longest[-60:]!r}")
        return " ".join(parts)

    # -- what kind of failure --------------------------------------------------------

    @classmethod
    def _kind(cls, error: BaseException, generations: Tuple[str, ...]) -> FailureKind:
        # Order matters where the classes overlap: LangChain's context overflow is also a
        # BadRequestError, and must not be read as one.
        if isinstance(error, _ContextOverflow):
            return FailureKind.REJECTED
        if isinstance(error, _LengthFinish):
            return FailureKind.TRUNCATED
        if isinstance(error, _ContentFilter) or type(error).__name__ in _REFUSAL_CLASS_NAMES:
            return FailureKind.REFUSED
        if isinstance(error, openai.APIConnectionError):  # timeouts included
            return FailureKind.TRANSIENT
        if isinstance(error, openai.APIStatusError):
            return cls._kind_of_status(error, generations)
        if isinstance(
            error, (openai.APIResponseValidationError, ValidationError, json.JSONDecodeError)
        ):
            return FailureKind.MALFORMED
        if isinstance(error, _OutputParser):
            return FailureKind.MALFORMED
        return FailureKind.UNKNOWN

    @classmethod
    def _kind_of_status(
        cls, error: openai.APIStatusError, generations: Tuple[str, ...]
    ) -> FailureKind:
        status = int(getattr(error, "status_code", 0) or 0)
        if status in _STATUS_TRANSIENT or status >= 500:
            return FailureKind.TRANSIENT
        if status in _STATUS_REJECTED:
            return FailureKind.REJECTED
        words = cls._provider_words(error)
        if _PROMPT_TOO_LONG.search(words):
            return FailureKind.REJECTED
        if _OUTPUT_LIMIT.search(words):
            return FailureKind.TRUNCATED
        if _REQUEST_REFUSED.search(words):
            return FailureKind.REJECTED
        if generations or _OUTPUT_REFUSED.search(words):
            return FailureKind.MALFORMED
        return FailureKind.REJECTED

    @classmethod
    def _provider_words(cls, error: openai.APIStatusError) -> str:
        """What the PROVIDER said, never what the model wrote.

        The model's text must not classify its own failure: a grade whose reason reads
        "the snippets do not cover the context window" is not a prompt that was too long.
        So the words are the body's `message` and `code`, plus any other string in it that
        is not an object — Groq puts its own sentence ("max completion tokens reached …")
        in `failed_generation` when there was no generation to show.
        """
        body = getattr(error, "body", None)
        if not isinstance(body, dict):
            # No structured body: the SDK's message is all there is.
            return f"{getattr(error, 'code', '') or ''} {getattr(error, 'message', '') or ''}"
        # Every string that is not an object, the provider's own fields included — at any
        # depth, so an upstream's message relayed by a gateway is read as well.
        notes = [text for text in cls._strings(body, skip=frozenset()) if "{" not in text]
        return " ".join([str(body.get("code") or ""), *notes])

    @staticmethod
    def _code(error: Optional[openai.APIStatusError]) -> Optional[str]:
        if error is None:
            return None
        code = getattr(error, "code", None)
        return str(code) if code not in (None, "") else None

    # -- what the model wrote --------------------------------------------------------

    @classmethod
    def _outputs(cls, error: BaseException) -> Iterator[str]:
        if isinstance(error, _LengthFinish):
            yield from cls._contents(getattr(error, "completion", None))
        if isinstance(error, openai.APIStatusError):
            yield from (text for text in cls._strings(error.body) if "{" in text)
        else:
            # A response the client could not use, attached to the exception: LangChain
            # does this for anything raised while parsing a structured response.
            payload = cls._json_of(getattr(error, "response", None))
            if isinstance(payload, dict) and "choices" in payload:
                yield from cls._contents(payload)
        if isinstance(error, ValidationError):
            for item in error.errors():
                if item.get("type") == "json_invalid" and isinstance(item.get("input"), str):
                    yield item["input"]
        if isinstance(error, json.JSONDecodeError) and isinstance(error.doc, str):
            yield error.doc
        llm_output = getattr(error, "llm_output", None)  # LangChain's OutputParserException
        if isinstance(llm_output, str) and llm_output:
            yield llm_output

    @classmethod
    def _contents(cls, completion: Any) -> Iterator[str]:
        """`choices[*].message.content` of a completion, as an object or as JSON.

        `content` only. A reasoning model's scratchpad travels beside it (`reasoning`), and
        an object drafted there is a draft, not the answer.
        """
        for choice in cls._field(completion, "choices") or []:
            content = cls._field(cls._field(choice, "message"), "content")
            if isinstance(content, str) and content:
                yield content

    @staticmethod
    def _field(value: Any, name: str) -> Any:
        if isinstance(value, dict):
            return value.get(name)
        return getattr(value, name, None)

    @staticmethod
    def _json_of(response: Any) -> Any:
        if not isinstance(response, httpx.Response):
            return None
        try:
            return response.json()
        except Exception:  # unread, streamed, or not JSON: nothing to read
            return None

    @classmethod
    def _strings(
        cls, value: Any, depth: int = 0, *, skip: frozenset = _PROVIDER_KEYS, level: int = 0
    ) -> Iterator[str]:
        """Every string in an error body except the fields named in `skip` — by default
        the provider's own — and, where a string is itself JSON (a gateway relaying its
        upstream's error body), the strings inside it too."""
        if level > _BODY_DEPTH:
            return
        if isinstance(value, dict):
            for key, item in value.items():
                if key in skip and isinstance(item, str):
                    continue
                yield from cls._strings(item, depth, skip=skip, level=level + 1)
        elif isinstance(value, list):
            for item in value:
                yield from cls._strings(item, depth, skip=skip, level=level + 1)
        elif isinstance(value, str) and value:
            yield value
            if depth < _NESTING_DEPTH and value.lstrip()[:1] in ("{", "["):
                try:
                    nested = json.loads(value)
                except _UNDECODABLE:
                    return
                yield from cls._strings(nested, depth + 1, skip=skip, level=level + 1)

    @staticmethod
    def _chain(error: BaseException) -> Tuple[BaseException, ...]:
        """The error and what it was raised from or during, outermost first."""
        links = []
        current: Optional[BaseException] = error
        while current is not None and current not in links and len(links) < _CHAIN_DEPTH:
            links.append(current)
            context = None if current.__suppress_context__ else current.__context__
            current = current.__cause__ or context
        return tuple(links)


@dataclass(frozen=True)
class Recovery(Generic[SchemaT]):
    """An object read out of a response that was refused."""

    value: SchemaT
    #: `as_sent` — the refused text was the object exactly; `embedded` — the object was
    #: inside other text (a fence, a sentence, a stop token); `unclosed` — the object was
    #: complete except for its own closing brace.
    how: str

    _WORDS = {
        "as_sent": "the refused text was already a valid object",
        "embedded": "object found inside surrounding text",
        "unclosed": "closing brace restored",
    }

    def describe(self) -> str:
        return self._WORDS.get(self.how, self.how)


class RejectedOutputReader(Generic[SchemaT]):
    """The schema's object, read out of text a provider or a parser refused — or nothing.

    An object is accepted only when the model demonstrably finished writing it: every
    field of the schema is present, and the whole validates against the schema. A default
    is never allowed to stand in for a field the model did not write — a grade assembled
    from defaults is a fabricated grade, which is what backend/agent/rag/evidence.py
    exists to prevent.

    Repair is exactly one thing: the closing brace of the OUTER object, when everything
    before it is complete. Strings, lists and inner objects are never closed, and nothing
    is accepted whose last value is a number — `0.9` may be the first half of `0.95`, and
    nothing in the text can tell.
    """

    #: How many `{` positions are tried as the start of an embedded object. A grade has
    #: one; a few dozen covers prose with braces in it, and bounds the cost of text that is
    #: mostly braces.
    _MAX_STARTS = 32

    def __init__(self, schema: Type[SchemaT]) -> None:
        self._schema = schema
        self._fields = frozenset(field.alias or name for name, field in schema.model_fields.items())

    def read(self, texts: Iterable[str]) -> Optional[Recovery[SchemaT]]:
        for text in texts:
            for how, candidate in self._candidates(text):
                value = self._accept(candidate)
                if value is not None:
                    return Recovery(value=value, how=how)
        return None

    def _candidates(self, text: str) -> Iterator[Tuple[str, Any]]:
        body = (text or "").strip()
        start = body.find("{")
        if start < 0:
            return
        exact = self._loads(body)
        if exact is not None:
            yield "as_sent", exact
        decoder = json.JSONDecoder()
        position, tried = start, 0
        while position >= 0 and tried < self._MAX_STARTS:
            try:
                value, _end = decoder.raw_decode(body, position)
            except _UNDECODABLE:
                pass
            else:
                yield "embedded", value
            position = body.find("{", position + 1)
            tried += 1
        tail = body[start:].rstrip()
        if tail and not tail[-1].isdigit():
            closed = self._loads(tail + "}")
            if closed is not None:
                yield "unclosed", closed

    def _accept(self, candidate: Any) -> Optional[SchemaT]:
        if not isinstance(candidate, dict) or not self._fields.issubset(candidate):
            return None
        try:
            return self._schema.model_validate(candidate)
        except ValidationError:
            return None

    @staticmethod
    def _loads(text: str) -> Any:
        try:
            return json.loads(text)
        except _UNDECODABLE:
            return None


@dataclass(frozen=True)
class StructuredResult(Generic[SchemaT]):
    """The object, and what it took to get it."""

    value: SchemaT
    #: In words, for a trace. Empty when the first answer was used as it came.
    notes: Tuple[str, ...] = ()
    attempts: int = 1


class StructuredCall(Generic[SchemaT]):
    """Ask a model for a schema's object, surviving what providers do to the answer.

    `retry_model` builds the model for the one retry, and is called only when a retry is
    actually needed — for the grader, the same model with more output room. Without it,
    an output failure the text cannot answer is raised as it came.
    """

    def __init__(
        self,
        schema: Type[SchemaT],
        *,
        purpose: str,
        retry_model: Optional[Callable[[], Any]] = None,
        reader: Optional[RejectedOutputReader[SchemaT]] = None,
    ) -> None:
        self._schema = schema
        self._purpose = purpose
        self._retry_model = retry_model
        self._reader = reader or RejectedOutputReader(schema)

    def invoke(self, model: Any, messages: list) -> StructuredResult[SchemaT]:
        try:
            return StructuredResult(self._ask(model, messages))
        except Exception as error:
            first = ProviderFailure.of(error)
        # Everything below runs OUTSIDE that handler on purpose. A retry made inside it
        # would carry the first failure as its context, and the second failure would then
        # be read — and its text searched — as if it were partly the first.
        recovered = self._recover(first)
        if recovered is not None:
            return StructuredResult(
                recovered.value, notes=(self._recovered_note(first, recovered),)
            )
        if not first.kind.retryable:
            logger.warning(
                "%s failed (%s: %s); not retried here",
                self._purpose,
                first.kind.value,
                first.describe(),
            )
            raise first.error
        retry = self._build_retry_model()
        if retry is None:
            raise first.error
        logger.warning(
            "%s got a %s response (%s); asking once more",
            self._purpose,
            first.kind.value,
            first.describe(),
        )
        retried = f"{self._purpose} retried once after a {first.kind.value} response"
        try:
            value = self._ask(retry, messages)
        except Exception as error:
            second = ProviderFailure.of(error)
        else:
            return StructuredResult(value, notes=(retried,), attempts=2)
        recovered = self._recover(second)
        if recovered is not None:
            return StructuredResult(
                recovered.value,
                notes=(retried, self._recovered_note(second, recovered)),
                attempts=2,
            )
        logger.warning(
            "%s failed again (%s: %s); giving up",
            self._purpose,
            second.kind.value,
            second.describe(),
        )
        # The second failure is the one raised: it is the most recent word from the
        # provider, and "try again" is now the honest answer.
        raise second.error

    def _ask(self, model: Any, messages: list) -> SchemaT:
        return model.with_structured_output(self._schema).invoke(messages)

    def _recover(self, failure: ProviderFailure) -> Optional[Recovery[SchemaT]]:
        if failure.kind not in (FailureKind.TRUNCATED, FailureKind.MALFORMED):
            # A refusal or a rejected request carries no answer, and a transport failure
            # never reached the model.
            return None
        recovered = self._reader.read(failure.generations)
        if recovered is not None:
            logger.warning(
                "%s recovered its object from a %s response (%s; %s)",
                self._purpose,
                failure.kind.value,
                recovered.describe(),
                failure.describe(),
            )
        return recovered

    def _recovered_note(self, failure: ProviderFailure, recovered: Recovery[SchemaT]) -> str:
        return f"{self._purpose} recovered from a {failure.kind.value} response ({recovered.describe()})"

    def _build_retry_model(self) -> Any:
        if self._retry_model is None:
            return None
        try:
            return self._retry_model()
        except Exception:
            # The failure worth reporting is the one the provider gave, not this.
            logger.warning("%s: the retry model could not be built", self._purpose, exc_info=True)
            return None


__all__ = [
    "FailureKind",
    "ProviderFailure",
    "Recovery",
    "RejectedOutputReader",
    "StructuredCall",
    "StructuredResult",
]
